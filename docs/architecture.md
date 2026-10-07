# Initial architecture

```text
CloudFront web UI
        |
        v
API layer (next milestone)
        |
        v
Amazon Bedrock AgentCore
  (Harness)
        |
        +--> Bedrock Claude/Qwen analysis
        +--> video worker tool
                  |
                  v
             S3 output video
```

Hard constraints from the participant guide:

- Agent capability must run on Amazon Bedrock AgentCore.
- The interactive web application must be delivered through CloudFront.
- Infrastructure must be defined using AWS CDK.
- Regional services must run in `us-east-1`.
