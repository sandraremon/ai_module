departments = [
    {
        "department_id": "D001",
        "department_name": "IT"
    },
    {
        "department_id": "D002",
        "department_name": "Human Resources"
    },
    {
        "department_id": "D003",
        "department_name": "Finance"
    }
]
employees = [
    {
        "employee_id": "E001",
        "employee_name": "Ahmed Ali",
        "department_id": "D001"
    },
    {
        "employee_id": "E002",
        "employee_name": "Sara Mohamed",
        "department_id": "D002"
    },
    {
        "employee_id": "E003",
        "employee_name": "Omar Hassan",
        "department_id": "D003"
    },
    {
        "employee_id": "E004",
        "employee_name": "Mona Ibrahim",
        "department_id": "D002"
    }
]
project = {
    "project_id": "P001",
    "project_summary": "Develop an HR Management System",
    "departments_involved": ["D001", "D002", "D003"]
}

import os
from dotenv import load_dotenv
from typing import Optional, Literal
from pydantic import BaseModel, Field
from langchain_google_genai import ChatGoogleGenerativeAI #to chat with the model
from google.cloud import firestore
from langchain_google_firestore import FirestoreLoader

# Load environment variables from the .env file
load_dotenv()
#loading data from database
# 1. Initialize Firestore client (uses default credentials)
db = firestore.Client(project=os.getenv("Project_ID"))

def get_project_context(project_id: str):

    # Retrieve project document
    project_ref = db.collection("projects").document(project_id)

    project_doc = project_ref.get()

    if not project_doc.exists:
        raise ValueError(
            f"Project {project_id} does not exist"
        )

    project_data = project_doc.to_dict()

    # Extract project information
    project_summary = project_data.get(
        "project_summary", ""
    )

    departments_involved = project_data.get(
        "departments_involved", []
    )

    employees_involved = project_data.get(
        "employees_involved", []
    )

    return {
        "project_summary": project_summary,
        "departments_involved": departments_involved,
        "employees_involved": employees_involved
    }

# Initialize Gemini
llm = ChatGoogleGenerativeAI(
    model="gemini-3.8-flash",
    google_api_key=os.getenv("GEMINI_API_KEY"),
    temperature=0.3 #you need some creativity but not so much
)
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


class MeetingAnalysis(BaseModel):
    tickets: list[Ticket] = Field(
        default_factory=list,
        description="List of actionable tickets extracted from the meeting."
    )

    meeting: Meeting



from langchain_core.output_parsers import JsonOutputParser

output_parser = JsonOutputParser(
    pydantic_object=MeetingAnalysis
)



from langchain_core.prompts import ChatPromptTemplate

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

Project Summary:
{project_summary}

DEPARTMENTS INVOLVED IN THIS PROJECT:
{departments_involved}

AVAILABLE PROJECT EMPLOYEES:
{employees_involved}

IMPORTANT RULES:

EMPLOYEE ASSIGNMENT:
- Employees provided above are already filtered by the
  departments involved in this project.
- You MUST assign employees only from this list.
- Never invent employee names.
- assignedTo must contain the exact employee name
  from the provided list.
- If no valid assignee can be identified, return null.
- Do not assign employees from departments outside
  the provided project departments.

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


chain=prompt|llm|output_parser

# #to be given its inputs
# result=chain.invoke({})

# def analyze_meeting(project_id: str, meeting_minutes: str):

#     # 1. Get project-specific information
#     project_context = get_project_context(project_id)

#     # 2. Inject project data into the prompt
#     result = chain.invoke({

#         "project_summary": project_context["project_summary"],

#         "departments_involved": project_context["departments_involved"],

#         "employees_involved": project_context["employees_involved"],

#         "meeting_minutes": meeting_minutes

#     })

#     return result

# def analyze_meeting(project_id: str, meeting_minutes: str):

#     # 1. Get project-specific information
#     project_context = get_project_context(project_id)

#     # 2. Inject project data into the prompt
#     result = chain.invoke({

#         "project_summary": project_context["project_summary"],

#         "departments_involved": project_context["departments_involved"],

#         "employees_involved": project_context["employees_involved"],

#         "meeting_minutes": meeting_minutes

#     })

#     return result


# result = analyze_meeting(
#     project_id="project_001",
#     meeting_minutes="""
#     Meeting Date: 25/11/2026

#     Ahmed will complete the login system
#     by 30/11/2026.

#     Sara will prepare the HR requirements.
#     This is a high priority task.
#     """
# )

# print(result)


department_ids = project["departments_involved"]

project_employees = [
    employee
    for employee in employees
    if employee["department_id"] in department_ids
]

department_map = {
    department["department_id"]: department["department_name"]
    for department in departments
}

project_departments = [
    department_map[department_id]
    for department_id in department_ids
    if department_id in department_map
]
employees_involved = [
    employee["employee_name"]
    for employee in project_employees
]

departments_involved = project_departments

meeting_minutes="""
    Meeting Date: 25/11/2026

    Ahmed will complete the login system
    by 30/11/2026.

    Sara will prepare the HR requirements.
    This is a high priority task.
    """

result = chain.invoke({
    "project_summary": project["project_summary"],
    "departments_involved": departments_involved,
    "employees_involved": employees_involved,
    "meeting_minutes": meeting_minutes
})

# #ex hardcoded
# project_id = "project_001"

# # Create meeting document
# meeting_ref = (
#     db.collection("projects")
#     .document(project_id)
#     .collection("meetings")
#     .document()
# )

# # Save meeting information
# meeting_ref.set({
#     "meeting_summary": result.meeting.meeting_summary,
#     "meeting_date": result.meeting.meeting_date,
#     "created_at": firestore.SERVER_TIMESTAMP
# })

# # Save tickets
# for ticket in result.tickets:

#     ticket_ref = meeting_ref.collection("tickets").document()

#     ticket_ref.set({
#         "title": ticket.title,
#         "description": ticket.description,
#         "dueDate": ticket.dueDate,
#         "assignedTo": ticket.assignedTo,
#         "assignedBy": ticket.assignedBy,
#         "department": ticket.department,
#         "priority": ticket.priority,
#         "status": "Pending",
#         "created_at": firestore.SERVER_TIMESTAMP
#     })

# print("Meeting and tickets saved successfully!")