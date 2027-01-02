"""Tables shared by the office and the chat system (SQLAlchemy).

The office's own tables (meetings, tasks, activity, incidents) stay in memory.py. Times are whole
milliseconds since 1970 in UTC, so SQLite and PostgreSQL store and sort them the same way.
"""
from __future__ import annotations

from sqlalchemy import JSON, BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Integer, MetaData, String, Text
from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

BigId = BigInteger().with_variant(Integer, "sqlite")  # SQLite only auto-numbers a plain INTEGER key


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s", "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s",
        "pk": "pk_%(table_name)s",
    })


# ---- who may log in -----------------------------------------------------------------
class AccessRole(Base):
    __tablename__ = "access_roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)  # office / chat


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120))
    role_id: Mapped[int] = mapped_column(ForeignKey("access_roles.id"), index=True)
    role: Mapped[AccessRole] = relationship()


class LoginSession(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # the token itself is only in the browser
    credential_tag: Mapped[str] = mapped_column(String(64))  # changing the password ends its sessions
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("access_roles.id"))
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)
    revoked_at: Mapped[int | None] = mapped_column(BigInteger)
    user: Mapped[User] = relationship()
    role: Mapped[AccessRole] = relationship()


# ---- the agent registry (filled from pa.office.AGENTS, see registry.py) ---------------
class Department(Base):
    __tablename__ = "departments"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class Agent(Base):
    __tablename__ = "agents"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # the same id the office uses
    name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(80))
    department_id: Mapped[str] = mapped_column(ForeignKey("departments.id"), index=True)
    description: Mapped[str] = mapped_column(Text)
    avatar: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean)
    department: Mapped[Department] = relationship()


# ---- conversations --------------------------------------------------------------------
class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (CheckConstraint("type IN ('direct', 'group')", name="type"),)
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    type: Mapped[str] = mapped_column(String(10))
    title: Mapped[str | None] = mapped_column(String(120))  # groups only
    direct_key: Mapped[str | None] = mapped_column(String(80), unique=True)  # one direct chat per user and agent
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    last_message_at: Mapped[int | None] = mapped_column(BigInteger, index=True)
    members: Mapped[list[ConversationMember]] = relationship(back_populates="conversation", cascade="all, delete-orphan")


class ConversationMember(Base):
    __tablename__ = "conversation_members"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (agent_id IS NULL)", name="user_or_agent"),
        UniqueConstraint("conversation_id", "user_id"),
        UniqueConstraint("conversation_id", "agent_id"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"), index=True)
    joined_at: Mapped[int] = mapped_column(BigInteger)
    left_at: Mapped[int | None] = mapped_column(BigInteger)
    conversation: Mapped[Conversation] = relationship(back_populates="members")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("(sender_user_id IS NULL) <> (sender_agent_id IS NULL)", name="user_or_agent"),
        UniqueConstraint("conversation_id", "client_id"),
        Index(None, "conversation_id", "id"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    sender_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sender_agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id"))
    body: Mapped[str] = mapped_column(Text)
    mentions: Mapped[list] = mapped_column(JSON, default=list)  # agent ids
    client_id: Mapped[str | None] = mapped_column(String(64))  # made by the browser: a resend is not saved twice
    created_at: Mapped[int] = mapped_column(BigInteger)


class MessageStatus(Base):
    __tablename__ = "message_status"
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    member_id: Mapped[int] = mapped_column(
        ForeignKey("conversation_members.id", ondelete="CASCADE"), primary_key=True, index=True)
    delivered_at: Mapped[int | None] = mapped_column(BigInteger)
    read_at: Mapped[int | None] = mapped_column(BigInteger)


class ConversationUserState(Base):
    __tablename__ = "conversation_user_state"
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    last_read_message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


# ---- the Engineering Agent (pa/engineering) ------------------------------------------------
class Project(Base):
    """A software project she may work on. Names of variables that hold secrets, never the secrets themselves."""
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    type: Mapped[str] = mapped_column(String(40), default="web application")
    aliases: Mapped[list] = mapped_column(JSON, default=list)          # other names people use for it
    git_provider: Mapped[str] = mapped_column(String(20), default="github")
    repo_url: Mapped[str] = mapped_column(String(300), default="")
    default_branch: Mapped[str] = mapped_column(String(120), default="main")
    local_path: Mapped[str] = mapped_column(String(500), default="")   # a clone on this computer: only ever read
    credential_env: Mapped[str] = mapped_column(String(80), default="GITHUB_TOKEN")
    backend: Mapped[str] = mapped_column(String(200), default="")
    frontend: Mapped[str] = mapped_column(String(200), default="")
    database: Mapped[str] = mapped_column(String(200), default="")
    components: Mapped[list] = mapped_column(JSON, default=list)       # folders with their test and build commands
    deployments: Mapped[list] = mapped_column(JSON, default=list)      # deployment targets
    access: Mapped[dict] = mapped_column(JSON, default=dict)           # login role -> view / run / approve / manage
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / disabled / removed
    health: Mapped[dict | None] = mapped_column(JSON)                  # result of the last check
    sync: Mapped[dict | None] = mapped_column(JSON)                    # what was seen in the repository last (engineering/sync.py)
    libraries: Mapped[dict | None] = mapped_column(JSON)               # result of the last look for known weaknesses
    created_at: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[int] = mapped_column(BigInteger)


class EngineeringTask(Base):
    __tablename__ = "engineering_tasks"
    __table_args__ = (
        UniqueConstraint("conversation_id", "message_id", "project_id"),   # one message never starts the same job twice
        CheckConstraint("status IN ('queued', 'running', 'waiting_approval', 'completed', 'failed', 'cancelled')",
                        name="status"),
    )
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))                      # the login it was asked with: decides the rights
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"), index=True)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(200))
    request: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), index=True)
    stage: Mapped[str] = mapped_column(String(20), default="work")     # what the worker does next: work / team / publish
    phase: Mapped[str] = mapped_column(String(200), default="")        # what is happening right now, in words
    plan: Mapped[dict | None] = mapped_column(JSON)
    branch: Mapped[str] = mapped_column(String(200), default="")
    base_commit: Mapped[str] = mapped_column(String(64), default="")
    commit: Mapped[str] = mapped_column(String(64), default="")
    pr_url: Mapped[str] = mapped_column(String(300), default="")
    files: Mapped[list] = mapped_column(JSON, default=list)
    diff: Mapped[str] = mapped_column(Text, default="")
    tests: Mapped[list] = mapped_column(JSON, default=list)
    risks: Mapped[list] = mapped_column(JSON, default=list)
    report: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    restarts: Mapped[int] = mapped_column(default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    options: Mapped[dict] = mapped_column(JSON, default=dict)          # plan_first, plan_ok, merge
    ci: Mapped[dict | None] = mapped_column(JSON)                      # the pull request and its checks, as GitHub says
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)
    updated_at: Mapped[int] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)


class TaskStep(Base):
    """A part of a large task, or the work of one colleague (tests, review, security, documentation) on a task."""
    __tablename__ = "task_steps"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(default=0)
    kind: Mapped[str] = mapped_column(String(20))                      # part / review
    agent: Mapped[str] = mapped_column(String(20))                     # engineer / tester / reviewer / security / docs
    title: Mapped[str] = mapped_column(String(200))
    instructions: Mapped[str] = mapped_column(Text, default="")
    files: Mapped[list] = mapped_column(JSON, default=list)
    depends_on: Mapped[list] = mapped_column(JSON, default=list)       # numbers of other parts
    priority: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending / running / done / failed / blocked
    attempts: Mapped[int] = mapped_column(default=0)
    checkpoint: Mapped[str] = mapped_column(String(64), default="")    # the files (Git's tree id) when it began
    result: Mapped[str] = mapped_column(Text, default="")
    findings: Mapped[list] = mapped_column(JSON, default=list)
    started_at: Mapped[int | None] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)


class ModelCall(Base):
    """One request to an AI: who answered, how long it took and how much it used. Never what was said."""
    __tablename__ = "model_calls"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    agent: Mapped[str] = mapped_column(String(40), default="")
    route: Mapped[str] = mapped_column(String(120))                    # provider/model
    problem: Mapped[str] = mapped_column(String(20), default="")       # empty: answered
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)


class TaskEvent(Base):
    """What happened in a task, in order. Written when it really happened, never in advance."""
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))                      # phase / plan / instruction / approval / problem
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("engineering_tasks.id", ondelete="CASCADE"), index=True)
    agent: Mapped[str] = mapped_column(String(20), default="engineer")
    tool: Mapped[str] = mapped_column(String(60))
    arguments: Mapped[dict] = mapped_column(JSON)
    ok: Mapped[bool] = mapped_column(Boolean)
    result: Mapped[str] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(BigInteger)


class Deployment(Base):
    __tablename__ = "deployments"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    target: Mapped[str] = mapped_column(String(60))
    adapter: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(20), default="deploy")  # deploy / rollback
    commit: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), index=True)        # waiting_approval / queued / running / succeeded / failed / rejected
    plan: Mapped[dict] = mapped_column(JSON, default=dict)             # steps, checks and settings that were approved
    external: Mapped[dict] = mapped_column(JSON, default=dict)         # the platform's own id and address of this run
    log: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)
    updated_at: Mapped[int] = mapped_column(BigInteger)


class Approval(Base):
    """A question to the CEO and the answer. Rows are never deleted: this is the history of decisions."""
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("engineering_tasks.id"), index=True)
    deployment_id: Mapped[int | None] = mapped_column(ForeignKey("deployments.id"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))               # of exactly what was shown
    summary: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))                    # pending / approved / rejected / changes_requested / withdrawn
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(BigInteger)
    decided_at: Mapped[int | None] = mapped_column(BigInteger)


class ProjectNote(Base):
    """What she knows about a project, apart from any conversation."""
    __tablename__ = "project_notes"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))      # overview / architecture / module / convention / decision / bug / document / change
    text: Mapped[str] = mapped_column(Text)
    commit: Mapped[str] = mapped_column(String(64), default="")
    files: Mapped[list] = mapped_column(JSON, default=list)               # the files it is about
    outdated: Mapped[bool] = mapped_column(Boolean, default=False)        # one of them has changed since
    task_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[int] = mapped_column(BigInteger)


class AuditEntry(Base):
    __tablename__ = "engineering_audit"
    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(60))
    project_id: Mapped[str | None] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[int] = mapped_column(BigInteger, index=True)


# ---- the agents' AI ---------------------------------------------------------------------
class ConversationMemory(Base):
    """An agent's notes about the older part of a long conversation (see chat/responder.py)."""
    __tablename__ = "conversation_memory"
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), primary_key=True)
    summary: Mapped[str] = mapped_column(Text)
    up_to_message_id: Mapped[int] = mapped_column(BigInteger)  # messages after this one are read in full
    updated_at: Mapped[int] = mapped_column(BigInteger)


class AppSetting(Base):
    """Choices made in the app itself. Never keys or passwords: those stay in the environment."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
