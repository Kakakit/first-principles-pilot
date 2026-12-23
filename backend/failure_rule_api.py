from typing import Literal, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import Field
from . import failure_rules as rules

router = APIRouter(prefix='/api/failure-rules')


class Library(rules.StrictModel):
    plans: list[rules.Plan] = Field(max_length=50)
    revision: str


class Selection(rules.StrictModel):
    project_id: str
    kind: Literal['chains','scans','attempts']
    target_id: str
    selection: Optional[rules.Plan] = None


class Preview(Selection):
    selection: rules.Plan
    rule_id: str
    item_id: str
    attempt_id: str
    acknowledge_unverified: bool = False


class Trial(rules.StrictModel):
    attempt_id: str
    plan: rules.Plan


def checked(fn,*args,**kwargs):
    try:
        return fn(*args,**kwargs)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        raise HTTPException(422,str(exc)) from exc


@router.get('')
def read():
    return checked(rules.library)


@router.post('')
def save(payload: Library):
    return checked(rules.save_library,payload.plans,payload.revision)


@router.get('/history')
def history(q: str=Query('',max_length=128),offset: int=Query(0,ge=0)):
    return checked(rules.find_history,q.strip(),offset)


@router.get('/seed/{key}')
def seed(key: str):
    return checked(rules.seed,key)


@router.post('/trial')
def trial(payload: Trial):
    record=checked(rules.ex.get,payload.attempt_id)
    checked(rules.recycle.assert_available,'attempts',payload.attempt_id,record)
    return {'row':checked(rules.evaluate,record,payload.plan.model_dump())}


@router.post('/report')
def report(payload: Selection):
    return checked(rules.report,**payload.model_dump())


@router.post('/preview')
def preview(payload: Preview):
    return checked(rules.proposal,**payload.model_dump())


@router.post('/validate')
def validate(payload: rules.Plan):
    return payload


class GrantAction(rules.StrictModel):
    project_id: str
    kind: Literal['chains','scans']
    target_id: str
    grant_id: str
    action: Literal['pause','resume','revoke']


@router.post('/automatic')
def automatic(payload: GrantAction):
    from .auto_recovery import change
    return checked(change,**payload.model_dump())
