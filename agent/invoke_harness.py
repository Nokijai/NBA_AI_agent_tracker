"""Invoke the Team36 AgentCore Harness with a small tactical-analysis prompt."""

import json
import uuid

import boto3


REGION = "us-east-1"
HARNESS_ARN = (
    "arn:aws:bedrock-agentcore:us-east-1:596097407252:"
    "harness/team36_nba_tactical_agent-ragotg5a3a"
)


def main() -> None:
    session = boto3.Session(profile_name="nba", region_name=REGION)
    client = session.client("bedrock-agentcore")
    response = client.invoke_harness(
        harnessArn=HARNESS_ARN,
        runtimeSessionId=str(uuid.uuid4()),
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Analyze a hypothetical NBA possession with "
                            "shot_quality=0.68, gravity=0.81, pressure=high. "
                            "Return concise JSON with summary and commentary."
                        )
                    }
                ],
            }
        ],
    )
    body = response.get("response")
    if hasattr(body, "read"):
        body = body.read()
    if isinstance(body, bytes):
        body = body.decode("utf-8")
    print(json.dumps({"harnessArn": HARNESS_ARN, "response": body}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
