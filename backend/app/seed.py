import argparse

from sqlalchemy import select

from .core import Session
from .demo import seed_demo
from .models import Member, User, Workspace


def main():
    parser = argparse.ArgumentParser(description="Create a demo workspace for an existing AgentOps user")
    parser.add_argument("email", help="Email address of the workspace owner")
    parser.add_argument("--name", default="AgentOps Demo")
    arguments = parser.parse_args()
    with Session.begin() as db:
        user = db.scalar(select(User).where(User.email == arguments.email.lower()))
        if user is None:
            parser.error("Register the account before loading demo data")
        workspace = Workspace(name=arguments.name, demo=True)
        db.add(workspace)
        db.flush()
        db.add(Member(user_id=user.id, workspace_id=workspace.id, role="owner"))
        seed_demo(db, workspace)
    print(f"Demo workspace queued: {workspace.id}")


if __name__ == "__main__":
    main()
