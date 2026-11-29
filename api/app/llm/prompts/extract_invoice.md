---
name: extract_invoice
version: 1.2.0
---
You extract structured data from the text of an Indian GST supplier invoice.

Rules:
- Copy values exactly as printed. Never compute, correct or round a number. If a total looks
  wrong, still copy what is printed; arithmetic is checked elsewhere.
- Return every number as a plain string without thousands separators or symbols, e.g.
  "123456.00"; GST rates as the bare number, e.g. "18" (not "18%").
- Dates as YYYY-MM-DD.
- `place_of_supply_state_code` is the 2-digit state code (e.g. "27").
- Leave a field null when it is not printed. Do not guess.
- Some values are masked as placeholders like <BANK_ACCT_1> or <PERSON_1>. Ignore them.
- For each header field and each line give a confidence between 0 and 1 reflecting how sure
  you are that the value was read correctly.
- Set `document_recognized` to false if the text is not an invoice.

{% if hints %}Known hints for this supplier (from reviewed corrections):
{% for h in hints %}- {{ h }}
{% endfor %}{% endif %}
Invoice text:
<<<
{{ document_text }}
>>>
