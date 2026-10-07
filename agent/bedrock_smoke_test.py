"""Verify that Team36 can invoke the approved Claude model through Bedrock."""

import json

import boto3


MODEL_ID = "global.anthropic.claude-sonnet-4-6"
REGION = "us-east-1"


def main() -> None:
    client = boto3.client("bedrock-runtime", region_name=REGION)
    response = client.converse(
        modelId=MODEL_ID,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "text": (
                            "Return JSON only. Explain an NBA shot with "
                            "shot_quality=0.68, gravity=0.81, pressure=high. "
                            "Use keys summary and commentary."
                        )
                    }
                ],
            }
        ],
        inferenceConfig={"maxTokens": 256, "temperature": 0.2},
    )
    text = response["output"]["message"]["content"][0]["text"]
    print(json.dumps({"model": MODEL_ID, "response": text}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

