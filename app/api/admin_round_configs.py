from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app import activity
from app.admin.errors import AdminConflict, AdminResourceNotFound, http_errors
from app.auth.dependencies import get_current_admin
from app.config import Settings
from app.db import ConditionFailedError
from app.db.models.round import RoundStatus
from app.db.models.round_config import RoundQuestionConfig
from app.db.repository import DomainsRepository, RoundsRepository, RoundQuestionConfigRepository
from app.dependencies import get_domains_repository, get_rounds_repository, get_round_config_repository, get_runtime_settings

router = APIRouter(prefix='/admin', tags=['admin-round-configurations'], dependencies=[Depends(get_current_admin)])
RoundNumber = Annotated[int, Path(ge=1, le=99)]
Code = Annotated[str, Path(min_length=1, pattern=r'^[^#/]+$')]

class ConfigDelete(BaseModel):
    last_modified_at: datetime

class ConfigWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mcq_count: int = Field(ge=0, strict=True)
    subjective_count: int = Field(ge=0, strict=True)
    last_modified_at: datetime | None = None

@router.get('/round/{number}/configurations', response_model=list[RoundQuestionConfig])
def list_configs(number: RoundNumber, settings: Settings = Depends(get_runtime_settings), rounds: RoundsRepository = Depends(get_rounds_repository), configs: RoundQuestionConfigRepository = Depends(get_round_config_repository)):
    with http_errors():
        if not rounds.get_round(settings.current_cycle, number):
            raise AdminResourceNotFound('round_not_found')
        return configs.get_configs_for_round(settings.current_cycle, number)

@router.post('/round/{number}/configurations/{code}', response_model=RoundQuestionConfig, status_code=status.HTTP_201_CREATED)
@router.put('/round/{number}/configurations/{code}', response_model=RoundQuestionConfig)
def save_config(number: RoundNumber, code: Code, payload: ConfigWrite, request: Request, settings: Settings = Depends(get_runtime_settings), rounds: RoundsRepository = Depends(get_rounds_repository), domains: DomainsRepository = Depends(get_domains_repository), configs: RoundQuestionConfigRepository = Depends(get_round_config_repository)):
    with http_errors():
        round_ = rounds.get_round(settings.current_cycle, number)
        if not round_: raise AdminResourceNotFound('round_not_found')
        if round_.status != RoundStatus.DRAFT: raise AdminConflict('round_not_draft')
        if not any(s.code == code for s in domains.get_subdomains()): raise AdminResourceNotFound('subdomain_not_found')
        old = configs.get_config(settings.current_cycle, number, code)
        if request.method == 'POST':
            if payload.last_modified_at is not None: raise AdminConflict('round_config_changed')
            if old: raise AdminConflict('round_config_exists')
        elif payload.last_modified_at is None or not old or old.last_modified_at != payload.last_modified_at:
            raise AdminConflict('round_config_changed')
        now = datetime.now(timezone.utc)
        record = RoundQuestionConfig(cycle=settings.current_cycle, round_number=number, subdomain_code=code,
            mcq_count=payload.mcq_count, subjective_count=payload.subjective_count,
            created_at=old.created_at if old else now, last_modified_at=now)
        condition = 'last_modified_at = :version' if old else 'attribute_not_exists(PK)'
        put = {'Item': configs._to_item(record), 'ConditionExpression': condition}
        if old: put['ExpressionAttributeValues'] = {':version': old.last_modified_at}
        revision = rounds.check_revision(round_)['ConditionCheck']
        revision['UpdateExpression'] = 'SET last_modified_at = :now'
        revision['ExpressionAttributeValues'][':now'] = now
        try:
            fields = {"mcq_count", "subjective_count"}
            activity.record(
                "configuration", "configuration_updated" if old else "configuration_added", code,
                cycle=settings.current_cycle, number=number, subdomain=code,
                before=old.model_dump(include=fields) if old else None, after=record.model_dump(include=fields),
            )
            activity.commit(configs.db, [{'Update': revision}, {'Put': put}])
        except ConditionFailedError as exc:
            raise AdminConflict('round_config_changed') from exc
        return record

@router.delete('/round/{number}/configurations/{code}', status_code=status.HTTP_204_NO_CONTENT)
def delete_config(number: RoundNumber, code: Code, payload: ConfigDelete, settings: Settings = Depends(get_runtime_settings), rounds: RoundsRepository = Depends(get_rounds_repository), configs: RoundQuestionConfigRepository = Depends(get_round_config_repository)):
    with http_errors():
        round_ = rounds.get_round(settings.current_cycle, number)
        if not round_: raise AdminResourceNotFound('round_not_found')
        if round_.status != RoundStatus.DRAFT: raise AdminConflict('round_not_draft')
        revision = rounds.check_revision(round_)['ConditionCheck']
        revision['UpdateExpression'] = 'SET last_modified_at = :now'
        revision['ExpressionAttributeValues'][':now'] = datetime.now(timezone.utc)
        old = configs.get_config(settings.current_cycle, number, code)
        if old:
            activity.record("configuration", "configuration_deleted", code, cycle=settings.current_cycle,
                            number=number, subdomain=code,
                            before=old.model_dump(include={"mcq_count", "subjective_count"}))
        activity.commit(configs.db, [{'Update': revision}, {'Delete': {'Key': {'PK': configs._pk(settings.current_cycle, number), 'SK': configs._sk(code)}, 'ConditionExpression': 'last_modified_at = :version', 'ExpressionAttributeValues': {':version': payload.last_modified_at}}}])
