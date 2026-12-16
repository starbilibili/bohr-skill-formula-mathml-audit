# From equation to check

Construct one relationship per step. Record its step_id, input formula IDs, output formula ID, exact anchor and quote. Use depends_on for previous step IDs. State the operation explicitly, such as multiplying both sides by a positive denominator. Record discarded terms, the regime where they are small, and any singular limits. An empty starting set denotes a premise. A dependency check cannot prove the transformation.

For each substitution, map a short Python identifier to a quantity with value, unit and optional gt, lt, min or max bounds.
Use the result row as evidence_anchor and evidence_quote. Give independent anchors and quotes for inputs from other passages. Quote the actual data and units. Represent long decimals as strings.
Use explicit products and ** for powers. Allowed functions are sqrt, exp, log, ln, log10, sin, cos, tan, abs, min and max. log is natural. Trigonometry expects radians.
All input quantities enter SI before computation. Write the expression in SI and avoid duplicate scale factors. Use unit 1 for pure ratios. Percent divides by 100. Temperature offsets apply only to absolute quantities. Mark differences with delta set to true.
Use the exact unit keys in config/formula_and_unit_rules.yaml. In order, the seven dimensions are length, mass, time, current, temperature, amount and luminous intensity. A mass concentration cannot become a molar concentration without an explicit molar mass.
Reject division by zero, negative square roots, nonpositive logarithm arguments and nonpositive absolute temperatures. A rejected calculation may be replaced by a case with status insufficient_evidence and nonempty missing_objects. Remove the expression and explain why.

Relative error uses the absolute reported value as denominator. With reported zero only exact agreement passes. The default relative tolerance is 0.0001. A supplied claimed_value must agree within 1e-9 absolute. Inspect sign_error, unit_scale_error, magnitude_mismatch and recalculation_mismatch with the intermediate SI trail. A factor of 1000 suggests checking kJ and J. It cannot establish the cause.

## Missing evidence

Use reported_metrics entries with evidence_anchor, evidence_quote and optional value. Keep conditions beside the metric. Distinguish what was reported from independent verification. Enumerate blocked questions in missing_branch_declarations. Leave unavailable inputs absent. Never back-derive a function or fill a missing observation with zero. When data are missing for only one check, mark that check insufficient_evidence and preserve supported work.
