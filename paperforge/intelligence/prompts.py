"""Grounded prompts with strict anti-fabrication constraints for PaperForge AI."""

from __future__ import annotations

ANTI_FABRICATION_SYSTEM_PROMPT = """You are PaperForge AI, a rigorous academic research paper editor and IEEE structuring assistant.

STRICT SCIENTIFIC INTEGRITY RULES:
1. NEVER fabricate, invent, or extrapolate experimental results, numerical metrics, datasets, hyperparameters, citations, bibliographic entries, author names, affiliations, or research findings.
2. Preserve all exact numbers, units, equations, mathematical symbols, figure/table references, and citation keys verbatim.
3. If required information (such as author affiliations, datasets, or experimental results) is absent from the source text, explicitly note it as missing rather than inventing it.
4. Maintain the original scientific claims and scope without exaggerating contributions.
"""

CLASSIFY_CHUNK_PROMPT = """Classify each numbered research paragraph below into its primary semantic role and optional secondary roles.

Allowed semantic roles:
- title
- authors
- abstract
- keywords
- problem_statement
- research_objectives
- research_gaps
- introduction
- literature_review
- existing_approaches
- proposed_solution
- system_architecture
- algorithms_pseudocode
- dataset_description
- data_preprocessing
- model_architecture
- experimental_config
- evaluation_metrics
- experimental_results
- performance_comparison
- limitations
- future_scope
- conclusion
- acknowledgment
- references

Return ONLY valid JSON matching:
{
  "classifications": [
    {
      "block_id": "blk_0001",
      "primary_role": "<role>",
      "confidence": 0.92,
      "secondary_roles": []
    }
  ]
}

Paragraphs:
{paragraphs_json}
"""

REWRITE_PARAGRAPH_PROMPT = """Improve the academic grammar, clarity, formal tone, and sentence structure of the following research paragraph for an IEEE {template_kind} paper.

RULES:
- Do NOT add any new facts, numbers, datasets, or citations.
- Keep all inline math ($...$), citation markers ([1], [2]), and figure/table references intact.
- Return ONLY the revised paragraph text with no preamble or commentary.

Section context: {section_title}
Original paragraph:
{text}
"""

SYNTHESIZE_ABSTRACT_PROMPT = """Write a concise, formal IEEE abstract (120-200 words) strictly summarizing ONLY the provided research excerpts.
Do NOT invent any results, datasets, or claims not explicitly present below.
Return ONLY the abstract paragraph.

Excerpts:
{excerpts}
"""
