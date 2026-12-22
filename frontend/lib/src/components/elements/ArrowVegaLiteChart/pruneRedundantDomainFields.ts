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
 * expressions applied on the way and whether they drop non-finite values of
 * the field.
 */
interface FieldLineage {
  field: string
  root: string
  filters: string[]
  dropsNonFinite: boolean
}

const isFieldRef = (entry: unknown): entry is FieldRef =>
  typeof entry === "object" &&
  entry !== null &&
  typeof (entry as Partial<ScaleDataRef>).data === "string" &&
  typeof (entry as Partial<ScaleDataRef>).field === "string"

const isFilter = (transform: Transforms): transform is FilterTransform =>
  transform.type === "filter"

/**
 * Traces a domain field to its root, the first dataset that loads or changes
 * rows, and collects the filters of the filter-only datasets in between.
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
  // The validity filter Vega-Lite adds for continuous fields contains this.
  const finiteCheck = `isFinite(+datum[${JSON.stringify(field)}])`
  return {
    field,
    root,
    filters,
    dropsNonFinite: filters.some(filter => filter.includes(finiteCheck)),
  }
}

/**
 * Whether the extent of `container` always contains the extent of
 * `candidate`: both read the same field from the same root, `candidate`
 * applies every filter of `container`, and `container` drops non-finite
 * values. Vega discards a field's whole extent when it holds ±Infinity, so a
 * field that keeps them can't stand in for one that drops them.
 */
const coversExtentOf = (
  container: FieldLineage,
  candidate: FieldLineage
): boolean =>
  container.dropsNonFinite &&
  container.field === candidate.field &&
  container.root === candidate.root &&
  container.filters.every(filter => candidate.filters.includes(filter))

/**
 * Drops the fields of a continuous scale's domain whose extent another field
 * of the domain always contains.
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
  // Only `{data, field}` entries can be redundant. In the
  // `{data, fields: ["a", "b"]}` form, each entry is a distinct field of one
  // dataset.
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
          coversExtentOf(other, lineage) &&
          // Of two fields that read the same rows, keep the first one.
          (otherIndex < index || !coversExtentOf(lineage, other))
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
 * Removes redundant fields from continuous-scale domains, so Vega doesn't log
 * "Infinite extent" warnings for layers that stay empty until a selection is
 * set. Returns a copy of the spec without the domain fields whose extent
 * another field of the same domain always contains.
 *
 * Vega-Lite unions every layer's dataset into a shared scale's domain. A layer
 * that filters its rows by a selection, such as a hover highlight with
 * `empty: false`, is empty until the selection is set. Vega computes one
 * extent per domain field and logs "Infinite extent" for each empty one: on
 * the first run, on each data change, and each time the selection clears.
 * The highlight's rows are a subset of a layer that only drops invalid and
 * non-finite values, such as the invisible points that detect the hover. That
 * layer's extent always contains the highlight's, so dropping the
 * highlight's field leaves the domain unchanged.
 */
export function pruneRedundantDomainFields(spec: Spec): Spec {
  return pruneScope(spec, new Map())
}
