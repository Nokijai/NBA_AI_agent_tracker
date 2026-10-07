# Current architecture

```text
Browser UI
   |
   +-- CloudFront --> private static S3 origin (OAC)
   |
   +-- /api/* --> API Gateway --> Lambda (pre-provisioned workload role)
                         |                 |
                         |                 +--> reads uploaded JSON/CSV
                         |                 +--> invokes AgentCore Harness
                         |                 +--> writes analysis JSON to S3
                         |
                         +-- short-lived presigned POST --> private input S3
```

The current agent analyzes supplied structured data only. Although the UI
accepts an MP4 upload, video frame extraction, visual analysis, overlay
generation, and final video rendering are not implemented yet.

Hard constraints from the participant guide:

- Agent capability must run on Amazon Bedrock AgentCore.
- The interactive web application must be delivered through CloudFront.
- Infrastructure must be defined using AWS CDK.
- Regional services must run in `us-east-1`.
- The assigned role blocks creation of some IAM resources; API Gateway
  CloudWatch role creation is disabled and Lambda uses the existing workload role.
