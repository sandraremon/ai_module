import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main


class MeetingApiTest(unittest.TestCase):
    def test_analysis_uses_project_context_and_returns_drafts(self):
        client = TestClient(main.app)
        with (
            patch.object(main, "get_project_id", return_value="firebase-project"),
            patch.object(main.id_token, "verify_firebase_token", return_value={
                "iss": "https://securetoken.google.com/firebase-project",
                "sub": "reviewer",
            }),
            patch.object(main, "get_db") as get_db,
            patch.object(main, "get_chain") as get_chain,
        ):
            db = get_db.return_value
            users = MagicMock()
            orgs = MagicMock()
            db.collection.side_effect = {"users": users, "organizations": orgs}.get
            profile = {"orgId": "org", "role": "orgAdmin", "name": "Ada"}
            user_doc = users.document.return_value.get.return_value
            user_doc.to_dict.return_value = profile
            user_doc.id = "reviewer"
            db.get_all.return_value = [user_doc]

            org_doc = orgs.document.return_value
            projects, departments = MagicMock(), MagicMock()
            org_doc.collection.side_effect = {
                "projects": projects, "departments": departments,
            }.get
            project = projects.document.return_value.get.return_value
            project.to_dict.return_value = {
                "name": "InSync", "projectSummary": "Earlier context",
                "memberIds": ["reviewer"], "depId": "engineering",
            }
            departments.document.return_value.get.return_value.to_dict.return_value = {
                "name": "Engineering",
            }
            get_chain.return_value.invoke.return_value = {
                "meeting": {"meeting_summary": "Decision made"},
                "tickets": [{"title": "Ship it", "description": "Ship the update",
                             "assignedTo": "Ada"}],
            }

            response = client.post("/meetings/analyze", headers={
                "Authorization": "Bearer token",
            }, json={"orgId": "org", "projectId": "project", "transcript": "Ship it"})

            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["tickets"][0]["assignedToId"], "reviewer")
            self.assertEqual(response.json()["meeting"]["meeting_summary"], "Decision made")
            orgs.document.assert_called_once_with("org")
            projects.document.assert_called_once_with("project")
            departments.document.assert_called_once_with("engineering")
            self.assertEqual(get_chain.return_value.invoke.call_args.args[0]["project_summary"],
                             "Earlier context")
            db.batch.assert_not_called()

    def test_cross_organization_request_never_reaches_model(self):
        with (
            patch.object(main, "get_project_id", return_value="firebase-project"),
            patch.object(main.id_token, "verify_firebase_token", return_value={
                "iss": "https://securetoken.google.com/firebase-project",
                "sub": "reviewer",
            }),
            patch.object(main, "get_db") as get_db,
            patch.object(main, "get_chain") as get_chain,
        ):
            db = get_db.return_value
            profile = db.collection.return_value.document.return_value.get.return_value
            profile.to_dict.return_value = {"orgId": "different-org", "role": "orgAdmin"}

            response = TestClient(main.app).post(
                "/meetings/analyze", headers={"Authorization": "Bearer token"},
                json={"orgId": "o", "projectId": "p", "transcript": "t"},
            )

            self.assertEqual(response.status_code, 403)
            db.collection.assert_called_once_with("users")
            get_chain.assert_not_called()

    def test_requires_authentication(self):
        response = TestClient(main.app).post(
            "/meetings/analyze", json={"orgId": "o", "projectId": "p", "transcript": "t"},
        )
        self.assertEqual(response.status_code, 401)
