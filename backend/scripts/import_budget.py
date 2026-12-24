"""
Load a monthly budget (categories, caps, bills, goals and pots) from JSON.
See budget.example.json. Reads stdin, so the file never enters the image:

    docker compose exec -T app python scripts/import_budget.py \
        --email you@example.com < budget.json            # preview only
    docker compose exec -T app python scripts/import_budget.py \
        --email you@example.com --apply < budget.json    # save

Existing categories, bills and goals are matched by name and left as they
are; only spending caps are updated. So it is safe to re-run.
"""
import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from dateutil.relativedelta import relativedelta

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func

from app.database import SessionLocal
from app.models import (
    Category, GoalEntry, PaymentSource, SavingsGoal, SpendingCap, Subscription, TxnType, User,
)
from app.schemas import GoalCreate, SubscriptionCreate


def by_name(db, model, name, *extra):
    return db.query(model).filter(func.lower(model.name) == name.strip().lower(), *extra).first()


def run(db, data, user, say):
    cats = {}

    def category(name, essential=True):
        key = name.strip().lower()
        if key not in cats:
            cat = by_name(db, Category, name, Category.type == TxnType.expense)
            if not cat:
                cat = Category(name=name.strip(), type=TxnType.expense, essential=essential)
                db.add(cat)
                db.flush()
                say(f"+ category  {cat.name}")
            cats[key] = cat
        return cats[key]

    for c in data.get("caps", []):
        cat = category(c["category"], c.get("essential", True))
        limit = Decimal(str(c["monthly_limit"]))
        if limit <= 0:
            sys.exit(f"Cap for {cat.name} must be above 0")
        cap = db.query(SpendingCap).filter(SpendingCap.category_id == cat.id).first()
        if cap is None:
            db.add(SpendingCap(category_id=cat.id, monthly_limit=limit))
            say(f"+ cap       {cat.name}: {limit}")
        elif cap.monthly_limit != limit:
            say(f"~ cap       {cat.name}: {cap.monthly_limit} -> {limit}")
            cap.monthly_limit = limit

    source = None
    if data.get("source"):
        source = by_name(db, PaymentSource, data["source"])
        if not source:
            sys.exit(f"Payment source not found: {data['source']}")

    next_month = date.today().replace(day=1) + relativedelta(months=1)
    for b in data.get("bills", []):
        b = dict(b)
        cat_name = b.pop("category")
        if by_name(db, Subscription, b["name"]):
            say(f"= bill      {b['name']} already there")
            continue
        if not b.get("next_due_date"):
            if b.get("billing_cycle", "monthly") != "monthly":
                say(f"! SKIPPED   {b['name']}: fill in next_due_date")
                continue
            b["next_due_date"] = next_month
        sub = SubscriptionCreate(**b, category_id=category(cat_name).id, source_id=source.id if source else None)
        db.add(Subscription(**sub.model_dump(), user_id=user.id))
        say(f"+ bill      {sub.name}: {sub.amount} {sub.billing_cycle.value}, due {sub.next_due_date}")

    for g in data.get("goals", []):
        g = dict(g)
        already = Decimal(str(g.pop("already_saved", 0)))
        if by_name(db, SavingsGoal, g["name"]):
            say(f"= {g.get('kind', 'goal'):<9} {g['name']} already there")
            continue
        goal = SavingsGoal(**GoalCreate(**g).model_dump())
        db.add(goal)
        db.flush()
        if already > 0:
            db.add(GoalEntry(goal_id=goal.id, user_id=user.id, amount=already, entry_date=date.today(), note="Opening balance"))
        say(f"+ {goal.kind:<9} {goal.name}: {goal.target_amount}, {goal.monthly_amount} a month")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--email", required=True, help="existing login that will own the entries")
    p.add_argument("--apply", action="store_true", help="save (default is a preview)")
    args = p.parse_args()

    data = json.load(sys.stdin)
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email.lower().strip()).first()
        if not user:
            sys.exit(f"No user {args.email}")
        run(db, data, user, print)
        if args.apply:
            db.commit()
            print("Saved.")
        else:
            db.rollback()
            print("Preview only, nothing saved. Add --apply to save.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
