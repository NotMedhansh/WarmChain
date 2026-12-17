# Deploying WarmChain to your AWS account

Written for someone who has not deployed to AWS before. Budget about 60 to 90
minutes the first time. Region used throughout: **ap-south-1 (Mumbai)**.

## Will this cost money?

| Step | Cost |
|---|---|
| Lambda, API Gateway, DynamoDB on-demand, S3, EventBridge, SQS, CloudWatch Logs at demo volume | Billable services, but demo traffic sits inside the free allowances / new-account credits. Expect about zero. |
| AWS Budgets alert | First two budgets are free. |
| Amplify Hosting | Has a free allowance for build minutes and hosting; one small site fits. |
| **Bedrock (`VisionMode=bedrock`)** | **Paid per call.** A fraction of a cent per photo with a small model. Check the Bedrock pricing page for the current rate. Capped at 200 calls a day by `VisionDailyCap`. |
| Load test | A few thousand requests. Inside the free allowances. |

The stack deploys with `VisionMode=mock` by default, so **nothing paid per call
runs until you choose to switch it on** in step 6.

A budget alert is an email, not a brake. Billing data can lag by several hours.
The real protection is that everything here is pay-per-request with throttling,
and that you run the teardown when the hackathon ends.

## 1. Install tools (free)

- AWS CLI v2: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html
- AWS SAM CLI: https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html
- Python 3.13, Node.js 20 or newer, Git

Check: `aws --version`, `sam --version`, `python --version`, `node --version`.

If your Python is 3.12, change `Runtime: python3.13` to `python3.12` in
`template.yaml`. `sam build` needs the same Python version on your machine.

## 2. Create deploy credentials (free)

Do not use root account keys.

1. AWS Console, IAM, Users, **Create user**, name `warmchain-deployer`.
2. Attach the policy `AdministratorAccess` directly. (Broad, but simple for a three-day hackathon. Delete the user afterwards, step 9.)
3. Open the user, **Security credentials**, **Create access key**, choose "Command Line Interface".
4. In a terminal: `aws configure`. Paste the key and secret, region `ap-south-1`, output `json`.

The key is stored in `~/.aws/credentials` on your computer. Never paste it into
code, the repo, a chat, or a screenshot.

Check: `aws sts get-caller-identity` prints your account ID.

## 3. Run the tests locally first (free)

```bash
pip install -r backend/requirements-dev.txt
cd backend && python -m pytest -q && cd ..
```

Expect `23 passed, 2 skipped`.

## 4. Deploy the backend (creates billable resources, expected cost about zero)

```bash
sam build
sam deploy --guided
```

Answer the questions:

| Question | Answer |
|---|---|
| Stack Name | `warmchain` |
| AWS Region | `ap-south-1` |
| AdminToken | Invent a password of 12+ characters. You will type it into the demo UI. |
| VisionMode | `mock` (switch later in step 6) |
| BedrockModelId, BedrockRegion, VisionDailyCap | press Enter for defaults |
| BudgetEmail | your email, to get budget alerts |
| BudgetLimitUsd | `5` |
| EnableForecastSchedule, ThrottleRate, ThrottleBurst | press Enter |
| Confirm changes before deploy | `y` |
| Allow SAM CLI IAM role creation | `y` |
| Disable rollback | `n` |
| ApiFunction has no authentication. Is this okay? | `y` (public demo API; admin routes need the token) |
| Save arguments to configuration file | `y` (`samconfig.toml` is git-ignored because it can hold your token) |

When it finishes, copy the **ApiUrl** output. Confirm the budget email AWS sends you.

## 5. Seed and verify

```bash
export API=https://xxxxxxxx.execute-api.ap-south-1.amazonaws.com    # your ApiUrl
export WARMCHAIN_ADMIN_TOKEN='the password you invented'

curl -s $API/health                                   # {"ok": true}
curl -s -X POST $API/admin/reset -H "x-admin-token: $WARMCHAIN_ADMIN_TOKEN"
curl -s $API/audit                                    # "ok": true, 26 items held
```

Then prove the concurrency guarantees on real DynamoDB:

```bash
WARMCHAIN_API=$API python -m pytest backend/tests/integration -q    # expect 2 passed
```

On Windows PowerShell use `$env:API = "..."` instead of `export`.

## 6. Turn on Bedrock (paid per call, optional)

First check that your account can call the model at all. This single call costs a tiny fraction of a cent:

```bash
aws bedrock-runtime converse --region ap-south-1 \
  --model-id apac.amazon.nova-lite-v1:0 \
  --messages '[{"role":"user","content":[{"text":"Reply with the word ok"}]}]'
```

- **Works:** run `sam build && sam deploy --guided` again and answer `bedrock` for VisionMode. Upload a real photo on the Donate tab; the note under it should read "AI suggestion (Amazon Bedrock)".
- **AccessDenied or a quota of zero:** new and free-plan accounts are sometimes restricted. Options, in order:
  1. Try `--region us-east-1 --model-id us.amazon.nova-lite-v1:0`. If that works, redeploy with `BedrockRegion=us-east-1` and `BedrockModelId=us.amazon.nova-lite-v1:0`.
  2. Ask the hackathon organisers on Discord; they can grant credits and know the account restrictions.
  3. Stay in mock mode. The donation flow still works with the donor filling in the form, and the UI labels the tags as simulated. Say so in the video.

If Bedrock fails at runtime for any reason, the app falls back to manual entry on its own.

## 7. Deploy the frontend on Amplify

1. Push this repository to a **public** GitHub repo (the rules require public).
2. AWS Console, Amplify, **Create new app**, GitHub, authorise, pick the repo and branch `main`.
3. Tick "My app is a monorepo" and enter `frontend` as the root. Amplify picks up `amplify.yml`.
4. Advanced settings, add environment variable `VITE_API_URL` = your ApiUrl.
5. Save and deploy. Open the `amplifyapp.com` URL.

Fallback if the GitHub connection misbehaves: in `frontend/`, create `.env.local`
containing `VITE_API_URL=<ApiUrl>`, run `npm install && npm run build`, zip the
contents of `dist/`, and use Amplify's "Deploy without Git" drag-and-drop.

`VITE_API_URL` is a public URL, not a secret. The admin token is never built
into the frontend; you type it during the demo.

## 8. Load test (real numbers)

```bash
python loadtest/run.py --api $API --token "$WARMCHAIN_ADMIN_TOKEN"
```

Paste the table from `loadtest/results/<timestamp>.md` into the README. The first
run includes Lambda cold starts; run it twice and report both, saying which is which.

## 9. Teardown (do this when judging is over)

```bash
aws s3 rm s3://$(aws cloudformation describe-stacks --stack-name warmchain \
  --query "Stacks[0].Outputs[?OutputKey=='PhotoBucketName'].OutputValue" --output text) --recursive
sam delete --stack-name warmchain
```

Then:

1. Amplify console, your app, Actions, **Delete app**.
2. CloudFormation console: delete the `aws-sam-cli-managed-default` stack (empty its S3 bucket first).
3. IAM: delete the `warmchain-deployer` access key and user.
4. Billing console, Bills: check again a day later that nothing is accruing.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `sam build` fails with "python3.13 not found" | Python version mismatch. See step 1. |
| 403 "Admin token missing or wrong" | Token typed in the UI differs from the `AdminToken` you deployed. |
| Frontend says it cannot reach the API | `VITE_API_URL` missing or has a typo. Redeploy the frontend after fixing. |
| Cold wave triggers but nothing moves | Check the allocator's CloudWatch logs and the dead-letter queue. `POST /admin/allocate` runs the engine synchronously as a workaround. |
| HTTP 429 during the load test | You hit the API throttle. That is the throttle working. Lower `--workers` or raise `ThrottleRate`, and report which. |
