"""Authenticated persisted benchmark predictions and explanations."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth.dependencies import current_user
from app.db.session import get_request_db_session
from app.models import User
from app.schemas.prediction import (
    CreatePredictionRequest, ExplanationResponse, PredictionEligibilityResponse,
    PredictionListResponse, PredictionResponse,
)
from app.services.persisted_prediction_service import (
    PredictionError, PredictionPersistenceError, PredictionUnavailable,
    create_prediction, get_prediction, list_predictions, prediction_eligibility,
)
from app.services.report_service import ReportServiceError


router = APIRouter(prefix="/api", tags=["persisted benchmark predictions"])


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ReportServiceError):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    if isinstance(exc, PredictionError):
        return HTTPException(status_code=exc.status_code, detail=str(exc))
    if isinstance(exc, PredictionUnavailable):
        return HTTPException(status_code=503, detail="The benchmark model or explanation is unavailable.")
    return HTTPException(status_code=500, detail="The benchmark prediction could not be persisted safely.")


@router.get("/clinical-records/{record_id}/prediction-eligibility", response_model=PredictionEligibilityResponse)
def get_prediction_eligibility(record_id: str, user: User = Depends(current_user),
                               session: Session = Depends(get_request_db_session)) -> PredictionEligibilityResponse:
    try:
        return PredictionEligibilityResponse(**prediction_eligibility(session, record_id=record_id, user=user))
    except (ReportServiceError, PredictionError) as exc:
        raise _http_error(exc) from exc


@router.post("/clinical-records/{record_id}/predictions", response_model=PredictionResponse, status_code=201)
def create_record_prediction(record_id: str, request: CreatePredictionRequest,
                             user: User = Depends(current_user),
                             session: Session = Depends(get_request_db_session)) -> PredictionResponse:
    try:
        prediction = create_prediction(session, record_id=record_id, user=user)
        return PredictionResponse.model_validate(prediction)
    except (ReportServiceError, PredictionError, PredictionUnavailable, PredictionPersistenceError) as exc:
        raise _http_error(exc) from exc


@router.get("/clinical-records/{record_id}/predictions", response_model=PredictionListResponse)
def list_record_predictions(record_id: str, user: User = Depends(current_user),
                            session: Session = Depends(get_request_db_session)) -> PredictionListResponse:
    try:
        predictions = list_predictions(session, record_id=record_id, user=user)
    except (ReportServiceError, PredictionError) as exc:
        raise _http_error(exc) from exc
    return PredictionListResponse(clinical_record_id=record_id,
                                  predictions=[PredictionResponse.model_validate(p) for p in predictions])


@router.get("/predictions/{prediction_id}", response_model=PredictionResponse)
def retrieve_prediction(prediction_id: str, user: User = Depends(current_user),
                        session: Session = Depends(get_request_db_session)) -> PredictionResponse:
    try:
        prediction = get_prediction(session, prediction_id=prediction_id, user=user)
    except (ReportServiceError, PredictionError) as exc:
        raise _http_error(exc) from exc
    return PredictionResponse.model_validate(prediction)


@router.get("/predictions/{prediction_id}/explanation", response_model=ExplanationResponse)
def retrieve_prediction_explanation(prediction_id: str, user: User = Depends(current_user),
                                     session: Session = Depends(get_request_db_session)) -> ExplanationResponse:
    try:
        prediction = get_prediction(session, prediction_id=prediction_id, user=user)
    except (ReportServiceError, PredictionError) as exc:
        raise _http_error(exc) from exc
    if prediction.shap_explanation is None:
        raise HTTPException(status_code=500, detail="The benchmark explanation is unavailable.")
    return ExplanationResponse.model_validate(prediction.shap_explanation)
