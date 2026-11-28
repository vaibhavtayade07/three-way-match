---
name: disambiguate_line
version: 1.0.0
---
An invoice line must be matched to one purchase-order line. Pick the candidate that refers to
the same physical item, or answer null if none does. Do not choose based on price alone.

Invoice line:
- description: {{ description }}
- HSN: {{ hsn_code }}
- UoM: {{ uom }}

Candidates (key | item code | description | HSN | UoM):
{% for c in candidates %}- {{ c.key }} | {{ c.item_code }} | {{ c.description }} | {{ c.hsn_code }} | {{ c.uom }}
{% endfor %}
Return `candidate_key` (one of the keys above, or null), a `confidence` between 0 and 1 as a
string, and a one-sentence `reason`.
