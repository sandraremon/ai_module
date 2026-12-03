import logging
import os
from functools import lru_cache
from typing import Annotated, Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from google.api_core.exceptions import TooManyRequests
from google.auth import exceptions as auth_errors
from google.auth.transport.requests import Request
from google.cloud import firestore
from google.oauth2 import id_token
from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field, StringConstraints

load_dotenv()
app = FastAPI(title="InSync meeting analysis")
logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)

DocumentId = Annotated[str, StringConstraints(
    min_length=1, max_length=256, pattern=r"^[^/]+$",
)]


class AnalysisRequest(BaseModel):
    orgId: DocumentId
    projectId: DocumentId
    transcript: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100_000,
    )]


class ProjectMember(BaseModel):
    id: str
    name: str


class Ticket(BaseModel):
    title: str = Field(
        ...,
        min_length=1,
        description="Name of the task ticket"
    )

    description: str = Field(
        ...,
        min_length=1,
        description="Detailed description of the task"
    )

    dueDate: Optional[str] = Field(
        None,
        description="Due date in DD/MM/YY format. Return null if not explicitly mentioned."
    )

    assignedTo: Optional[str] = Field(
        None,
        description="Full name of the employee assigned to the task. Must match an employee in the provided project team. Return null if no valid assignee exists."
    )

    assignedBy: Optional[str] = Field(
        None,
        description="Full name of the person assigning the task, if explicitly identified. Return null otherwise."
    )

    department: Optional[str] = Field(
        None,
        description="Department responsible for this task. Must match a department involved in the project."
    )

    priority: Optional[Literal["Low", "Medium", "High"]] = Field(
        None,
        description="Task priority. Return null if it cannot be determined from the meeting."
    )


class Meeting(BaseModel):
    meeting_summary: str = Field(
        ...,
        description="Meeting summary including important discussions, decisions, and key tasks."
    )

    meeting_date: Optional[str] = Field(
        None,
        description="Meeting date in DD/MM/YY format. Return null if not mentioned."
    )

#meeting analysis and meeting ticket
class MeetingAnalysis(BaseModel):
    tickets: list[Ticket] = Field(
        default_factory=list,
        description="List of actionable tickets extracted from the meeting."
    )

    meeting: Meeting

class ReviewTicket(Ticket):
    assignedToId: str | None


class AnalysisResponse(BaseModel):
    meeting: Meeting
    tickets: list[ReviewTicket]
    members: list[ProjectMember]


output_parser = JsonOutputParser(pydantic_object=MeetingAnalysis)

prompt = ChatPromptTemplate.from_messages([
    (
        "system",
        """
You are the meeting intelligence engine for InSync.

Your responsibilities:
1. Analyze meeting minutes.
2. Extract actionable tasks as tickets.
3. Identify the responsible department for each ticket.
4. Assign tickets only to employees provided in the project team.
5. Produce a concise but comprehensive meeting summary.

PROJECT CONTEXT:

Project Details:
{project_details}

Project Summary:
{project_summary}

DEPARTMENTS INVOLVED IN THIS PROJECT:
{departments_involved}

AVAILABLE PROJECT EMPLOYEES:
{employees_involved}

IMPORTANT RULES:

EMPLOYEE ASSIGNMENT:
- Employees provided above are members of this project.
- You MUST assign employees only from this list.
- Never invent employee names.
- assignedTo must contain the exact employee name
  from the provided list.
- If no valid assignee can be identified, return null.
- Do not assign employees from departments outside
  the provided project team.

DEPARTMENT IDENTIFICATION:
- Identify the department responsible for each task.
- Use only departments listed in the project context.
- Never invent departments.
- If the department cannot be determined, return null.

DEADLINES:
- Never invent deadlines.
- Extract due dates only when explicitly mentioned.
- Use DD/MM/YY format.
- Return null if no deadline is specified.

PRIORITY:
- Use only Low, Medium, or High.
- Determine priority from explicit statements or
  clear urgency in the meeting.
- Return null if priority cannot be determined.

ASSIGNED BY:
- Identify the person who assigned the task only
  when explicitly stated or clearly established.
- Return null otherwise.

MEETING:
- Extract the meeting date if available.
- Use DD/MM/YY format.
- Never invent meeting dates.
- Include important discussions, decisions,
  and relevant tasks in the summary.

OUTPUT:
{format_instructions}

Return valid JSON only.
Do not include markdown or additional explanations.
"""
    ),
    (
        "human",
        """
Analyze the following meeting minutes:

{meeting_minutes}
"""
    )
]).partial(
    format_instructions=output_parser.get_format_instructions()
)


def get_project_id():
    project_id = os.getenv("FIREBASE_PROJECT_ID") or os.getenv("Project_ID")
    if not project_id:
        raise HTTPException(503, "Firebase project is not configured.")
    return project_id


@lru_cache
def get_db(project_id):
    return firestore.Client(project=project_id)


@lru_cache
def get_chain():
    llm = ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        google_api_key=os.environ["GEMINI_API_KEY"],
        transport="rest",
        timeout=45,
        max_retries=1,
    )
    return prompt | llm | output_parser


def authenticate(credentials: Annotated[
    HTTPAuthorizationCredentials | None, Depends(bearer)
]) -> str:
    if credentials is None:
        raise HTTPException(401, "Sign in to analyze a meeting.")
    project_id = get_project_id()
    try:
        claims = id_token.verify_firebase_token(
            credentials.credentials, Request(), audience=project_id,
        )
    except auth_errors.TransportError:
        raise HTTPException(503, "Firebase authentication is unavailable.") from None
    except (ValueError, auth_errors.GoogleAuthError):
        raise HTTPException(401, "Invalid Firebase session.") from None

    uid = claims.get("sub")
    if claims.get("iss") != f"https://securetoken.google.com/{project_id}" or not uid:
        raise HTTPException(401, "Invalid Firebase session.")
    return uid


def get_project_context(db, request: AnalysisRequest, uid: str):
    users = db.collection("users")
    user = users.document(uid).get().to_dict() or {}
    if user.get("orgId") != request.orgId:
        raise HTTPException(403, "You do not have access to this organization.")

    org = db.collection("organizations").document(request.orgId)
    ref = org.collection("projects").document(request.projectId)
    project = ref.get().to_dict()
    if project is None:
        raise HTTPException(404, "Project not found.")

    member_ids = project.get("memberIds") or []
    department_id = project.get("depId")
    role = user.get("role")
    if not (
        role == "orgAdmin"
        or (role == "depHead" and department_id and user.get("depId") == department_id)
        or uid in member_ids
    ):
        raise HTTPException(403, "You do not have access to this project.")

    members = []
    member_refs = [users.document(member_id) for member_id in set(member_ids)]
    for snapshot in db.get_all(member_refs) if member_refs else ():
        member = snapshot.to_dict() if snapshot else None
        if not member:
            continue
        if member.get("orgId") == request.orgId and member.get("name"):
            members.append(ProjectMember(id=snapshot.id, name=member["name"]))
    members.sort(key=lambda member: (member.name.casefold(), member.id))

    department = (
        org.collection("departments").document(department_id).get().to_dict() or {}
        if department_id else {}
    )
    recent_meetings = ref.collection("meetings").order_by(
        "creationDate", direction=firestore.Query.DESCENDING,
    ).limit(3).stream()
    summaries = [project.get("projectSummary") or ""]
    summaries.extend(meeting.to_dict().get("summary") or "" for meeting in recent_meetings)
    context = {
        "project_details": "\n".join(
            (project.get("name") or "", project.get("description") or ""),
        ),
        "project_summary": "\n".join(filter(None, summaries)),
        "departments_involved": [department["name"]] if department.get("name") else [],
        "employees_involved": [member.name for member in members],
        "meeting_minutes": request.transcript,
    }
    return context, members


@app.post("/meetings/analyze", response_model=AnalysisResponse)
def analyze_meeting(request: AnalysisRequest, uid: Annotated[str, Depends(authenticate)]):
    try:
        context, members = get_project_context(get_db(get_project_id()), request, uid)
    except HTTPException:
        raise
    except Exception as error:
        logger.error("Firestore context lookup failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not read project context from Firestore.") from None

    try:
        result = MeetingAnalysis.model_validate(get_chain().invoke(context))
    except TooManyRequests:
        raise HTTPException(429, "Gemini quota is currently exhausted.") from None
    except Exception as error:
        logger.error("Meeting analysis failed (%s)", type(error).__name__)
        raise HTTPException(502, "Could not generate a meeting review.") from None

    members_by_name = {}
    for member in members:
        name = member.name.strip().casefold()
        members_by_name[name] = member.id if name not in members_by_name else None
    tickets = [
        ReviewTicket(
            **ticket.model_dump(),
            assignedToId=members_by_name.get((ticket.assignedTo or "").strip().casefold()),
        )
        for ticket in result.tickets
    ]
    return AnalysisResponse(meeting=result.meeting, tickets=tickets, members=members)



@app.get("/me")
def get_user_info(uid: Annotated[str, Depends(authenticate)]):
    try:
        user = get_db(get_project_id()).collection("users").document(uid).get().to_dict()
    except Exception as error:
        logger.error("Firestore user lookup failed (%s)", type(error).__name__)
        raise HTTPException(503, "Could not read user info from Firestore.") from None
    if not user:
        raise HTTPException(404, "User not found.")
    return {"id": uid, "name": user.get("name"), "email": user.get("email")}