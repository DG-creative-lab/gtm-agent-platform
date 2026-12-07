"""Explicit consent for bounded model framing over an exact reviewed source."""
from dataclasses import dataclass
from acquisition.creative import SourceEvidenceReview
from .intake import intake_identity

GENERATION_CAPABILITY = 'creative.intake_email.v3'

@dataclass(frozen=True)
class IntakeEmailGenerationRequest:
    context_request_id: str
    preview_id: str
    evidence: SourceEvidenceReview
    allow_model_generation: bool

    def __post_init__(self):
        for value in (self.context_request_id,self.preview_id):intake_identity(value)
        if type(self.evidence) is not SourceEvidenceReview or self.allow_model_generation is not True:
            raise ValueError('Review the exact sources and explicitly allow two model requests for synthetic email framing')

def generation_request_from(value):
    if type(value) is not dict or set(value)!={'context_request_id','preview_id','evidence','allow_model_generation'}:
        raise ValueError('Use exact generation request fields')
    evidence=value['evidence']
    if (type(evidence) is not dict or set(evidence)!={'reference_ids','checked_on','review_days','note','confirmed_official_sources','confirmed_exact_wording'}
        or type(evidence['reference_ids']) is not list):
        raise ValueError('Use an exact evidence review')
    return IntakeEmailGenerationRequest(**(value|{'evidence':SourceEvidenceReview(**(evidence|{'reference_ids':tuple(evidence['reference_ids'])}))}))
