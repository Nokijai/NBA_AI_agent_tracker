import * as cdk from "aws-cdk-lib";
import * as bedrockagentcore from "aws-cdk-lib/aws-bedrockagentcore";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as s3 from "aws-cdk-lib/aws-s3";
import { Construct } from "constructs";

export class BroadcastCodeStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    if (cdk.Stack.of(this).region !== "us-east-1") {
      throw new Error("Hackathon resources must be deployed in us-east-1");
    }

    const siteBucket = new s3.Bucket(this, "SiteBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const distribution = new cloudfront.Distribution(this, "SiteDistribution", {
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(siteBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_GET_HEAD_OPTIONS,
        cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
      },
      errorResponses: [403, 404].map((httpStatus) => ({
        httpStatus,
        responseHttpStatus: 200,
        responsePagePath: "/index.html",
        ttl: cdk.Duration.seconds(0),
      })),
    });

    const harness = new bedrockagentcore.CfnHarness(this, "TacticalAgentHarness", {
      harnessName: "team36_nba_tactical_agent",
      executionRoleArn: `arn:aws:iam::${this.account}:role/NBAHackathonWorkloadRole`,
      model: {
        bedrockModelConfig: {
          modelId: "global.anthropic.claude-sonnet-4-6",
          maxTokens: 512,
          temperature: 0.2,
        },
      },
      systemPrompt: [
        {
          text: [
            "You are CourtVision AI, an NBA tactical analysis agent.",
            "Explain only what is supported by the supplied possession data.",
            "Return concise JSON with summary, commentary, and overlays.",
            "Each overlay must include type, start_time, end_time, and label.",
          ].join(" "),
        },
      ],
      maxIterations: 4,
      maxTokens: 512,
      timeoutSeconds: 120,
    });

    new cdk.CfnOutput(this, "CloudFrontUrl", {
      value: `https://${distribution.distributionDomainName}`,
      description: "Public hackathon web application URL",
    });

    new cdk.CfnOutput(this, "SiteBucketName", {
      value: siteBucket.bucketName,
      description: "Upload frontend/dist here after deployment",
    });

    new cdk.CfnOutput(this, "AgentHarnessArn", {
      value: harness.attrArn,
      description: "Amazon Bedrock AgentCore Harness ARN",
    });

  }
}
