# desk2app for Python

Send push notifications to iPhones that open the right page of your web app, and ask people to approve actions with Face ID. Works with Django, Flask, FastAPI, scripts, cron jobs and AI agents. No dependencies, Python 3.9+.

```bash
pip install git+https://github.com/desk2app/desk2app-python
```

## Send a notification

```python
from desk2app import Desk2App

d2a = Desk2App()  # reads DESK2APP_API_KEY

d2a.notifications.send(
    "New lead",
    user_id="42",              # your own user id
    body="Acme BV asked for a quote",
    deep_link="/leads/123",    # opens this page of your web app
)
```

## Ask for approval before an AI agent acts

```python
req = d2a.approvals.request("Send quote Q-2041?", user_id="42", body="€4,850 to Acme BV")

try:
    answer = d2a.approvals.wait(req["id"], timeout=600)
    approved = answer["decision"] == "approve"
except TimeoutError:
    approved = False
```

In a web server, use a webhook instead of waiting:

```python
from desk2app import verify_webhook

event = verify_webhook(raw_body, request.headers.get("desk2app-signature"), webhook_secret)
if event["type"] == "approval.decided" and event["data"]["decision"] == "approve":
    ...
```

## Let a user connect their iPhone

```python
link = d2a.pairing.create("42", display_name="Anna")
# show link["url"] as a link and QR code, plus link["code"], to this logged-in user only
```

## Scripts without a website

In the [dashboard](https://desk2app.com/dashboard), choose **Add a system without a website**. Then `user_id` is optional and `deep_link` can be any https URL.

Errors raise `Desk2AppError` with `status`, `code` and `message`. Keep the API key on your server, never in frontend code.

[Quickstart](https://desk2app.com/docs/quickstart) · [FastAPI guide](https://desk2app.com/docs/send-with-fastapi) · [Django guide](https://desk2app.com/docs/send-with-django) · [Flask guide](https://desk2app.com/docs/send-with-flask) · [REST API](https://desk2app.com/openapi.json)

Made by [DIGEO](https://digeo.nl). MIT licence.

## Questions people ask

- [Human-in-the-loop approval for LangGraph](https://desk2app.com/answers/langgraph-human-in-the-loop-phone)
- [Approve an AI agent's actions from your phone](https://desk2app.com/answers/approve-ai-agent-actions-from-phone)
- [Phone alert when a cron job fails](https://desk2app.com/answers/cron-job-failure-phone-alert)
- [What push notification services cost in 2026](https://desk2app.com/answers/push-notification-service-pricing)

