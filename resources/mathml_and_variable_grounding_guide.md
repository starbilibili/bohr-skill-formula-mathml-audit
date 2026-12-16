# Locating the right definition

1. Inspect the publisher record first. Save doc_id, source_id, paragraph_id and formula_id. The first is a local file index. The next three identify the paper, paragraph and expression. A generated P number is an index, not a publisher identifier.
2. Compare the catalog link. If the signatures or labels disagree, inspect the raw XML. Catalog position alone supplies no algebraic relation. A nonexact link requires review.
3. Read the AST children left to right. In mfrac they are numerator and denominator. For mroot the index comes second. msqrt encloses all its children. For msubsup and munderover the lower attachment precedes the upper one. Keep the scope of each msub or msup. An mtable under mfenced can encode a matrix or a piecewise rule. Count rows and inspect empty cells.
4. Distinguish charge from powers, and chemical labels from products. Check \(C_{\text{ads},0}\), \(\Delta G^{\ddagger}\) and \(\text{Fe}^{2+}\) at their own bases. Preserve the glyph and original attribute tree when TeX is ambiguous. A raw tex-math disagreement can reflect formatting alone.
5. Search for the symbol, units and defining verbs. Cite the paragraph that supplies the definition, even when it differs from the equation paragraph. Use its exact anchor from the inspector. Bridges have a tilde between paragraph IDs. References, catalog entries and case instructions cannot support definitions.
6. For explicit_in_paper give the literal defining phrase, a longer quote and any quoted unit or range. For inferred_from_context explain what permits the inference in basis. For domain_background_supplement record outside knowledge only as an annotation. If the meaning is unavailable use unreported. Omitted unit and range become unreported_unit and unreported_range.

If two papers reuse an equation identifier, use separate scoped runs or report the ambiguity. Never merge their variable records.
