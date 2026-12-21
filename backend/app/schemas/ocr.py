from pydantic import BaseModel


class OCRResponse(BaseModel):
    success: bool
    filename: str
    page_count: int
    character_count: int
    extracted_text: str
