from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import GoalEntry, SavingsGoal, User
from app.schemas import GoalCreate, GoalEntryIn, GoalOut, GoalUpdate
from app.utils.goals import finish_month, needed_per_month

router = APIRouter(prefix="/goals", tags=["goals"])

ZERO = Decimal("0")


def _get_or_404(db: Session, goal_id: int, lock: bool = False) -> SavingsGoal:
    goal = db.get(SavingsGoal, goal_id, with_for_update=lock)
    if not goal:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Goal not found")
    return goal


def _saved(db: Session, goal_id: int) -> Decimal:
    return Decimal(
        db.query(func.coalesce(func.sum(GoalEntry.amount), 0)).filter(GoalEntry.goal_id == goal_id).scalar()
    )


def _out(goal: SavingsGoal, saved: Decimal) -> GoalOut:
    today = date.today()
    remaining = max(goal.target_amount - saved, ZERO)
    return GoalOut(
        id=goal.id, name=goal.name, kind=goal.kind, target_amount=goal.target_amount,
        monthly_amount=goal.monthly_amount, starts_on=goal.starts_on, due_date=goal.due_date, note=goal.note,
        saved=saved, remaining=remaining,
        finish_month=finish_month(remaining, goal.monthly_amount, goal.starts_on, today),
        needed_per_month=needed_per_month(remaining, goal.due_date, goal.starts_on, today),
    )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A goal with that name already exists")


@router.get("", response_model=list[GoalOut])
def list_goals(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    totals = dict(
        db.query(GoalEntry.goal_id, func.sum(GoalEntry.amount)).group_by(GoalEntry.goal_id).all()
    )
    goals = db.query(SavingsGoal).order_by(SavingsGoal.kind, SavingsGoal.due_date, SavingsGoal.name).all()
    return [_out(g, Decimal(totals.get(g.id, 0))) for g in goals]


@router.post("", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def create_goal(body: GoalCreate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    goal = SavingsGoal(**body.model_dump())
    db.add(goal)
    _commit(db)
    return _out(goal, ZERO)


@router.patch("/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: int, body: GoalUpdate, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    goal = _get_or_404(db, goal_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(goal, field, value)
    _commit(db)
    return _out(goal, _saved(db, goal_id))


@router.post("/{goal_id}/entries", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def add_entry(goal_id: int, body: GoalEntryIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Move money in (positive) or take it out (negative)."""
    # Locked so two withdrawals at once can't both pass the balance check.
    goal = _get_or_404(db, goal_id, lock=True)
    saved = _saved(db, goal_id)
    if saved + body.amount < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Only {saved} is saved here")
    db.add(GoalEntry(goal_id=goal_id, user_id=user.id, **body.model_dump()))
    db.commit()
    return _out(goal, saved + body.amount)


@router.delete("/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(goal_id: int, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    db.delete(_get_or_404(db, goal_id))
    db.commit()
