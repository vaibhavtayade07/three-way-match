# Open questions

Ambiguities found in `SPEC.md`, with the safer option that was chosen.

1. **Should a clerk be able to reject a critical case?** SPEC §3 limits clerks to
   approve/reject below the clerk limit. Chosen: clerks can neither approve nor reject critical
   or above-limit cases; the owner decides (D-009).

2. **What does "extraction failed" mean for routing?** Chosen: no `ExtractedInvoice` could be
   produced at all (unreadable PDF, unknown layout, LLM failure). Validation problems on a
   produced extraction still go through matching, with `EXTRACTION_UNCERTAIN` (critical)
   added, so the reviewer sees all context.

3. **Should an L0 case with an unreadable document wait for a human?** The diagram routes
   extraction failures to `human_review`, but §6 says every L0 case ends in `observed`.
   Chosen: L0 always ends in `observed`.

4. **Price variance below the PO price.** §7 says `|inv − po| / po > 0`, so a lower price is also
   a variance. Kept as specified (it is still minor when within tolerance).

5. **Per-invoice absolute price tolerance.** `price_tolerance_abs` is "per invoice"; we sum
   line impacts across the invoice and mark all price variances minor only if every line is
   within the percentage *and* the total impact is within the absolute limit.

6. **Already-invoiced quantities** come from ledger postings (with their allocations), not from
   cases still awaiting approval. Two invoices for the same PO line awaiting approval at once
   will both look available until one is posted; the Executor's posting then makes the second
   re-check stricter only if it is re-matched. Chosen to keep posting the single source of truth.

7. **L4.** Shown and disabled with the specified text; the API rejects `L4` with HTTP 400.
