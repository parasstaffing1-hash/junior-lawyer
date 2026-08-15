BUILTIN_PACKS = {
    "india_litigation_case_management": {
        "name_en": "India Litigation Case Management",
        "name_hi": "भारत वाद प्रबंधन",
        "jurisdiction": "India",
        "proceeding_type": "general_litigation",
        "court_level": None,
        "description": "A non-substantive workflow pack for matter operations. It intentionally contains no statutory limitation period.",
        "verified": False,
        "source_name": "Internal workflow template",
        "source_citation": "Not a statement of law",
        "match_terms": ["litigation", "hearing", "pleadings", "vad", "sunvai", "case management"],
        "steps": [
            {"code": "matter_opening", "sequence": 10, "name_en": "Matter opening", "name_hi": "मामला प्रारंभ", "required": True, "checklist": ["Conflict check", "Client/matter identifiers", "Authority to act"]},
            {"code": "source_documents", "sequence": 20, "name_en": "Source documents", "name_hi": "स्रोत दस्तावेज़", "required": True, "checklist": ["Collect pleadings/orders", "OCR/index", "Verify dates and parties"]},
            {"code": "issues_and_evidence", "sequence": 30, "name_en": "Issues and evidence", "name_hi": "मुद्दे और साक्ष्य", "required": True, "checklist": ["Review facts", "Resolve contradictions", "Build evidence matrix"]},
            {"code": "research_and_drafting", "sequence": 40, "name_en": "Research and drafting", "name_hi": "शोध और मसौदा", "required": True, "checklist": ["Verify authorities", "Prepare draft", "Lawyer review"]},
            {"code": "hearing_preparation", "sequence": 50, "name_en": "Hearing preparation", "name_hi": "सुनवाई तैयारी", "required": True, "checklist": ["Read last order", "Check directions", "Prepare hearing note"]},
            {"code": "post_hearing_compliance", "sequence": 60, "name_en": "Post-hearing compliance", "name_hi": "सुनवाई पश्चात अनुपालन", "required": True, "checklist": ["Record directions", "Create reviewed deadlines", "Assign compliance"]},
        ],
        "deadline_rules": [],
    },
    "section_138_ni_act_complaint": {
        "name_en": "Section 138 NI Act complaint",
        "name_hi": "धारा 138 परक्राम्य लिखत अधिनियम शिकायत",
        "jurisdiction": "India",
        "proceeding_type": "criminal_complaint",
        "court_level": None,
        "description": "Workflow for a cheque-dishonour complaint under Section 138 of the Negotiable Instruments Act, 1881. It records the steps and the arithmetic a junior must verify; it does not state the law itself.",
        "verified": False,
        "source_name": "Internal workflow template",
        "source_citation": "Not a statement of law",
        "match_terms": ["cheque", "dishonour", "dishonor", "138", "ni act", "negotiable instruments", "bank memo", "return memo", "चेक", "अस्वीकृत"],
        "steps": [
            {"code": "cheque_details", "sequence": 10, "name_en": "Cheque and presentment", "name_hi": "चेक और भुगतान प्रस्तुति", "required": True, "checklist": ["Cheque number and date", "Drawee bank", "Presentment within validity", "Amount"]},
            {"code": "dishonour_memo", "sequence": 20, "name_en": "Dishonour and bank memo", "name_hi": "अस्वीकृति और बैंक ज्ञापन", "required": True, "checklist": ["Return memo with reason", "Memo date", "Cheque returned unpaid"]},
            {"code": "demand_notice", "sequence": 30, "name_en": "Demand notice", "name_hi": "मांग नोटिस", "required": True, "checklist": ["Notice within 30 days of memo", "Demand in writing", "Proof of service"]},
            {"code": "complaint_window", "sequence": 40, "name_en": "Complaint window", "name_hi": "शिकायत की समय सीमा", "required": True, "checklist": ["Complaint within limitation", "Verify limitation arithmetic", "Jurisdiction check"]},
            {"code": "documents_and_filing", "sequence": 50, "name_en": "Documents and filing", "name_hi": "दस्तावेज़ और दाखिल", "required": True, "checklist": ["Complaint", "Affidavit", "List of dates", "Document index", "Annexures"]},
        ],
        "deadline_rules": [],
    }
}


def get_catalog() -> list[dict]:
    return [{"code": code, **{k: v for k, v in data.items() if k not in {"steps", "deadline_rules"}}, "step_count": len(data["steps"]), "deadline_rule_count": len(data["deadline_rules"])} for code, data in BUILTIN_PACKS.items()]
