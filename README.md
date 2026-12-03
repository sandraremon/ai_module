# InSync meeting analysis API

Run this service from the Python workspace with Python 3.10 or newer.

```sh
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Set `FIREBASE_PROJECT_ID` (or the existing `Project_ID`) to the Firebase
project used by Flutter. Set `GOOGLE_APPLICATION_CREDENTIALS` to the path of
the service account JSON, or configure Application Default Credentials.
Set `GEMINI_API_KEY`. The optional `GEMINI_MODEL` defaults to
`gemini-3.5-flash-lite`.

Start Flutter from the InSync workspace. An iOS simulator can use the default
`http://localhost:8000`. For the Android emulator use:

```sh
flutter run --dart-define=MEETING_API_URL=http://10.0.2.2:8000
```

Use an HTTPS API URL on physical devices and in production. Open **My Projects**,
select a project, paste the transcript, and select **Analyze meeting**. Review
the summary, edit or decline tickets, then select **Save meeting**.

FastAPI verifies the user's Firebase ID token and reads the project, department,
project members and recent meeting summaries. Flutter saves the meeting and
accepted tickets together under `organizations/{orgId}/projects/{projectId}`.
Each saved ticket has a `meetingId` and starts in `todo`.

The signed-in user needs Firestore access to the project and its meeting and
ticket collections. **My Tickets** and **Priority Tickets** also use the
collection-group index in InSync's `firestore.indexes.json`. If the index is
missing from the Firebase project, deploy the index configuration with
`firebase deploy --only firestore:indexes` from InSync. Preserve any existing
indexes when applying it.

Run the API tests with `python -m unittest discover -s tests -v`.
