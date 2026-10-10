"""Invoke the Team36 AgentCore Harness with a small tactical-analysis prompt."""

import json
import os
import uuid

import boto3


REGION = os.environ.get("AWS_REGION", "us-east-1")
PROFILE = os.environ.get("AWS_PROFILE", "nba")
HARNESS_ARN = os.environ.get("AGENTCORE_HARNESS_ARN")


def main() -> None:
    if not HARNESS_ARN:
        raise SystemExit("Set AGENTCORE_HARNESS_ARN from the current CDK AgentHarnessArn output.")
    session = boto3.Session(profile_name=PROFILE, region_name=REGION)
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
                            "You are a strict data formatter, not an analyst. "
                            "Do not interpret or contextualize any values. "
                            "Return exactly one JSON object and no markdown. "
                            "Use summary exactly `Structured input received; "
                            "values are preserved as provided.` and commentary "
                            "exactly `No tactical interpretation is available "
                            "because metric definitions and video-frame alignment "
                            "have not been configured.` Set overlays to []. "
                            "Example data: shot_quality=0.68, gravity=0.81, "
                            "pressure=high."
                        )
                    }
                ],
            }
        ],
    )
    text_parts = []
    for event in response["stream"]:
        delta = event.get("contentBlockDelta", {}).get("delta", {})
        if delta.get("text"):
            text_parts.append(delta["text"])
        if event.get("internalServerException"):
            raise RuntimeError(event["internalServerException"])
        if event.get("validationException"):
            raise RuntimeError(event["validationException"])
        if event.get("runtimeClientError"):
            raise RuntimeError(event["runtimeClientError"])

    print(
        json.dumps(
            {"harnessArn": HARNESS_ARN, "response": "".join(text_parts)},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
