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

// Keep these imports type-only: Metric imports this module statically and
// loads Vega lazily.
import type {
  Data,
  FilterTransform,
  Scale,
  ScaleDataRef,
  Scope,
  Spec,
  Transforms,
} from "vega"

/**
 * Scale types whose multi-field domain is the union of each field's extent.
 * Discrete and quantile domains collect values instead, so dropping a field
 * could change them.
 */
const EXTENT_SCALE_TYPES = new Set<Scale["type"]>([
  // Vega defaults to a linear scale.
  undefined,
  "linear",
  "log",
  "pow",
  "sqrt",
  "symlog",
  "time",
  "utc",
  "sequential",
])

type FieldRef = ScaleDataRef & { field: string }

/**
 * A domain field traced back to its `root` dataset, with the filter
 * expressions applied on the way.
 */
interface FieldLineage {
  field: string
  root: string
  filters: string[]
}

const isFieldRef = (entry: unknown): entry is FieldRef =>
  typeof entry === "object" &&
  entry !== null &&
  typeof (entry as Partial<ScaleDataRef>).data === "string" &&
  typeof (entry as Partial<ScaleDataRef>).field === "string"

const isFilter = (transform: Transforms): transform is FilterTransform =>
  transform.type === "filter"

/**
 * Follows `source` through datasets that only filter rows, up to the first
 * dataset that loads or changes rows.
 */
function getLineage(
  { data, field }: FieldRef,
  datasets: ReadonlyMap<string, Data>
): FieldLineage {
  const filters: string[] = []
  let root = data
  // Bounded, because the spec isn't validated yet and could have a cycle.
  for (let step = 0; step < datasets.size; step++) {
    const def = datasets.get(root)
    const transforms = def?.transform ?? []
    if (
      !def ||
      !("source" in def) ||
      typeof def.source !== "string" ||
      "values" in def ||
      "url" in def ||
      def.on !== undefined ||
      !transforms.every(isFilter)
    ) {
      break
    }
    filters.push(...transforms.map(transform => transform.expr))
    root = def.source
  }
  return { field, root, filters }
}

/**
 * Whether `other` reads every row of `lineage`: both read the same field from
 * the same root, and `lineage` applies every filter of `other`.
 */
const readsAllRowsOf = (other: FieldLineage, lineage: FieldLineage): boolean =>
  other.field === lineage.field &&
  other.root === lineage.root &&
  other.filters.every(filter => lineage.filters.includes(filter))

/**
 * Drops the fields of a continuous scale's domain whose rows another field of
 * the domain already reads.
 */
function pruneScale(scale: Scale, datasets: ReadonlyMap<string, Data>): Scale {
  const { domain } = scale
  if (
    !EXTENT_SCALE_TYPES.has(scale.type) ||
    !domain ||
    typeof domain !== "object" ||
    !("fields" in domain)
  ) {
    return scale
  }
  // Only data refs can be pruned. Fields given by name
  // (`{data, fields: ["a", "b"]}`) all read one dataset under distinct names.
  const fields: unknown[] = domain.fields
  const lineages = fields.map(entry =>
    isFieldRef(entry) ? getLineage(entry, datasets) : undefined
  )
  const kept = fields.filter((_, index) => {
    const lineage = lineages[index]
    return (
      lineage === undefined ||
      !lineages.some(
        (other, otherIndex) =>
          other !== undefined &&
          otherIndex !== index &&
          readsAllRowsOf(other, lineage) &&
          // Of two fields that read the same rows, keep the first one.
          (otherIndex < index || !readsAllRowsOf(lineage, other))
      )
    )
  })
  return kept.length === fields.length
    ? scale
    : ({ ...scale, domain: { ...domain, fields: kept } } as Scale)
}

/** Prunes the scales of a scope and of its nested group marks. */
function pruneScope<T extends Scope>(
  scope: T,
  parentDatasets: ReadonlyMap<string, Data>
): T {
  // A group mark sees its own datasets and those of its ancestors.
  const datasets = new Map(parentDatasets)
  scope.data?.forEach(def => datasets.set(def.name, def))
  return {
    ...scope,
    ...(scope.scales && {
      scales: scope.scales.map(scale => pruneScale(scale, datasets)),
    }),
    ...(scope.marks && {
      marks: scope.marks.map(mark =>
        mark.type === "group" ? pruneScope(mark, datasets) : mark
      ),
    }),
  }
}

/**
 * Returns a copy of a Vega spec without the continuous-scale domain fields
 * whose rows another field of the same domain already reads.
 *
 * Vega-Lite unions every layer's dataset into a shared scale's domain. A layer
 * that filters its rows by a selection, such as a hover highlight with
 * `empty: false`, is empty until the selection is set. Vega computes one
 * extent per domain field and logs "Infinite extent" for each empty one: on
 * the first run, on each data change, and each time the selection clears.
 * The filtered rows are a subset of another layer's rows with the same field
 * values, so dropping their field leaves the domain unchanged.
 */
export function pruneRedundantDomainFields(spec: Spec): Spec {
  return pruneScope(spec, new Map())
}
