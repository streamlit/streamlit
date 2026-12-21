/**
 * Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import {
  type Data,
  logger,
  parse,
  type Scale,
  type Spec,
  View,
  Warn,
} from "vega"
import { compile, type TopLevelSpec } from "vega-lite"

import { pruneRedundantDomainFields } from "./pruneRedundantDomainFields"

const VALUES = [
  { x: 0, y: 1, c: "a" },
  { x: 1, y: 4, c: "a" },
  { x: 0, y: 2, c: "b" },
  { x: 1, y: 3, c: "b" },
]

const ENCODING = {
  x: { field: "x", type: "quantitative" },
  y: { field: "y", type: "quantitative" },
} as const

/**
 * A chart with the hover highlight layers of `st.line_chart` and
 * `st.metric` sparklines: invisible points select the nearest x, and a third
 * layer draws only the selected points.
 */
const withHoverHighlight = (
  layer: object,
  values: object[] = VALUES
): TopLevelSpec =>
  ({
    data: { values },
    layer: [
      layer,
      {
        mark: { type: "point", opacity: 0 },
        encoding: ENCODING,
        params: [
          {
            name: "hover",
            select: {
              type: "point",
              encodings: ["x"],
              nearest: true,
              on: "pointermove",
              clear: "pointerout",
            },
          },
        ],
      },
      {
        transform: [{ filter: { param: "hover", empty: false } }],
        mark: "point",
        encoding: ENCODING,
      },
    ],
  }) as TopLevelSpec

/**
 * Runs a headless view through four steps: first run, same-shape data swap,
 * hover-in, and hover-out. Returns:
 * - `warningsPerStep`: "Infinite extent" warnings of the first run, the data
 *   swap, and the hover-out (which also counts any from the hover-in).
 * - `domainsPerStep`: the x and y domains after each of the four steps.
 */
async function runChart(
  vgSpec: Spec
): Promise<{ warningsPerStep: number[]; domainsPerStep: unknown[][] }> {
  const warn = vi.fn()
  const view = new View(parse(vgSpec), {
    renderer: "none",
    logger: Object.assign(logger(Warn), { warn }),
  })
  const warningsPerStep: number[] = []
  const domainsPerStep: unknown[][] = []
  const recordDomains = (): void => {
    domainsPerStep.push(["x", "y"].map(name => view.scale(name).domain()))
  }
  let warningCount = 0
  const runStep = async (): Promise<void> => {
    await view.runAsync()
    recordDomains()
    const total = warn.mock.calls.filter(([message]) =>
      String(message).includes("Infinite extent")
    ).length
    warningsPerStep.push(total - warningCount)
    warningCount = total
  }

  try {
    await runStep()

    view.data(
      "source_0",
      VALUES.map(row => ({ ...row, y: row.y + 1 }))
    )
    await runStep()

    // Hover the points at x = 1, then move away.
    view.insert("hover_store", [
      { fields: view.signal("hover_tuple_fields"), values: [1] },
    ])
    await view.runAsync()
    recordDomains()
    view.remove("hover_store", () => true)
    await runStep()

    return { warningsPerStep, domainsPerStep }
  } finally {
    view.finalize()
  }
}

describe("pruneRedundantDomainFields", () => {
  it.each([
    [
      "line",
      withHoverHighlight({
        mark: "line",
        encoding: { ...ENCODING, color: { field: "c", type: "nominal" } },
      }),
    ],
    [
      "stacked bar",
      withHoverHighlight({
        mark: "bar",
        encoding: { ...ENCODING, color: { field: "c", type: "nominal" } },
      }),
    ],
    [
      "area with a y2 datum",
      withHoverHighlight({
        mark: "area",
        encoding: { ...ENCODING, y2: { datum: 1 } },
      }),
    ],
  ])(
    "keeps the domains of a %s chart with a hover highlight and logs no Infinite extent warnings",
    async (_chart, spec) => {
      const original = await runChart(compile(spec).spec)
      const pruned = await runChart(
        pruneRedundantDomainFields(compile(spec).spec)
      )

      // Vega-Lite warns without the prune (vega/vega-lite#6922). If this
      // fails after an upgrade, check whether the prune is still needed.
      expect(original.warningsPerStep.every(count => count > 0)).toBe(true)
      expect(pruned.warningsPerStep).toEqual([0, 0, 0])
      expect(pruned.domainsPerStep).toEqual(original.domainsPerStep)
    }
  )

  it("keeps the domains of a line chart whose data has infinite values", async () => {
    // Vega discards the extent of the line layer, which holds the infinite
    // value, so the invisible points supply the domains.
    const spec = withHoverHighlight({ mark: "line", encoding: ENCODING }, [
      ...VALUES,
      { x: 2, y: Number.POSITIVE_INFINITY, c: "a" },
    ])
    const original = await runChart(compile(spec).spec)
    const pruned = await runChart(
      pruneRedundantDomainFields(compile(spec).spec)
    )

    // The y domain includes Vega-Lite's default zero baseline.
    expect(original.domainsPerStep[0]).toEqual([
      [0, 2],
      [0, 4],
    ])
    expect(pruned.domainsPerStep).toEqual(original.domainsPerStep)
  })

  it("still warns when no row has the encoded field", async () => {
    // Like a misspelled column name: no row has a `y` value.
    const spec = withHoverHighlight(
      { mark: "line", encoding: ENCODING },
      VALUES.map(({ x, c }) => ({ x, c }))
    )
    const pruned = await runChart(
      pruneRedundantDomainFields(compile(spec).spec)
    )

    expect(pruned.warningsPerStep[0]).toBeGreaterThan(0)
    // The data swap adds `y` values, which ends the warnings.
    expect(pruned.warningsPerStep.slice(1)).toEqual([0, 0])
  })

  /** The validity filter Vega-Lite adds for a continuous `x` field. */
  const VALID_X = 'isValid(datum["x"]) && isFinite(+datum["x"])'

  const DATA: Data[] = [
    { name: "source", values: VALUES },
    { name: "other", values: VALUES },
    {
      name: "valid",
      source: "source",
      transform: [{ type: "filter", expr: VALID_X }],
    },
    {
      name: "validAgain",
      source: "source",
      transform: [{ type: "filter", expr: VALID_X }],
    },
    {
      name: "hovered",
      source: "valid",
      transform: [{ type: "filter", expr: "hover" }],
    },
    {
      name: "formula",
      source: "valid",
      transform: [{ type: "formula", expr: "datum.x * 2", as: "x" }],
    },
    {
      name: "merged",
      source: ["valid", "other"],
      transform: [{ type: "filter", expr: "hover" }],
    },
    {
      name: "triggered",
      source: "valid",
      on: [{ trigger: "hover", insert: "hover" }],
      transform: [{ type: "filter", expr: "hover" }],
    },
  ]

  const getPrunedDomain = (
    domain: Scale["domain"],
    type?: Scale["type"]
  ): Scale["domain"] =>
    pruneRedundantDomainFields({
      data: DATA,
      scales: [{ name: "x", type, domain } as Scale],
    }).scales?.[0].domain

  it("drops only fields whose extent another field of the domain contains", () => {
    const domain = {
      fields: [
        { data: "source", field: "x" },
        { data: "valid", field: "x" },
        { data: "hovered", field: "x" },
        { data: "hovered", field: "y" },
        [0],
        { signal: "extra" },
      ],
      sort: true,
    }

    expect(getPrunedDomain(domain)).toEqual({
      fields: [
        { data: "source", field: "x" },
        // `source` keeps non-finite values, so it can't stand in for `valid`.
        { data: "valid", field: "x" },
        { data: "hovered", field: "y" },
        [0],
        { signal: "extra" },
      ],
      sort: true,
    })
    // The input spec is not modified.
    expect(domain.fields).toHaveLength(6)
  })

  it("keeps the first of two fields that read the same rows", () => {
    expect(
      getPrunedDomain({
        fields: [
          { data: "validAgain", field: "x" },
          { data: "valid", field: "x" },
        ],
      })
    ).toEqual({ fields: [{ data: "validAgain", field: "x" }] })
  })

  const SUBSET_DOMAIN = {
    fields: [
      { data: "valid", field: "x" },
      { data: "hovered", field: "x" },
    ],
  }

  it("prunes the domain of a time scale", () => {
    expect(getPrunedDomain(SUBSET_DOMAIN, "time")).toEqual({
      fields: [{ data: "valid", field: "x" }],
    })
  })

  // Discrete and quantile domains collect values, so dropping a field could
  // change them.
  it.each(["ordinal", "band", "quantile"] as const)(
    "keeps every domain field of a %s scale",
    type => {
      expect(getPrunedDomain(SUBSET_DOMAIN, type)).toEqual(SUBSET_DOMAIN)
    }
  )

  it.each([
    ["changes rows", "formula"],
    ["is another root", "other"],
    ["has several sources", "merged"],
    ["has triggers", "triggered"],
  ])("keeps the field of a dataset that %s", (_description, data) => {
    const domain = {
      fields: [
        { data: "valid", field: "x" },
        { data, field: "x" },
      ],
    }

    expect(getPrunedDomain(domain)).toEqual(domain)
  })

  it("prunes scales of nested group marks against their parent datasets", () => {
    const spec = pruneRedundantDomainFields({
      data: DATA,
      marks: [
        {
          type: "group",
          data: [
            {
              name: "groupHovered",
              source: "valid",
              transform: [{ type: "filter", expr: "hover" }],
            },
          ],
          scales: [
            {
              name: "x",
              domain: {
                fields: [
                  { data: "valid", field: "x" },
                  { data: "groupHovered", field: "x" },
                ],
              },
            },
          ],
        },
      ],
    })

    expect(spec.marks?.[0]).toMatchObject({
      scales: [{ domain: { fields: [{ data: "valid", field: "x" }] } }],
    })
  })
})
