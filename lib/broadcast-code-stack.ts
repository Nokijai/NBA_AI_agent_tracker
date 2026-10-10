import * as cdk from "aws-cdk-lib";
import * as bedrockagentcore from "aws-cdk-lib/aws-bedrockagentcore";
import * as apigateway from "aws-cdk-lib/aws-apigateway";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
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

    const uploadBucket = new s3.Bucket(this, "UploadBucket", {
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      enforceSSL: true,
      cors: [
        {
          allowedMethods: [s3.HttpMethods.POST],
          allowedOrigins: ["*"],
          allowedHeaders: ["*"],
          exposedHeaders: ["ETag"],
          maxAge: 3600,
        },
      ],
      lifecycleRules: [
        { expiration: cdk.Duration.days(7), prefix: "input/" },
        { expiration: cdk.Duration.days(30), prefix: "output/" },
      ],
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const workloadRole = iam.Role.fromRoleArn(
      this,
      "WorkloadRole",
      `arn:aws:iam::${this.account}:role/NBAHackathonWorkloadRole`,
      { mutable: false },
    );

    const harness = new bedrockagentcore.CfnHarness(this, "TacticalAgentHarness", {
      harnessName: "team36_nba_tactical_agent",
      executionRoleArn: `arn:aws:iam::${this.account}:role/NBAHackathonWorkloadRole`,
      model: {
        bedrockModelConfig: {
          modelId: "global.anthropic.claude-sonnet-4-6",
          maxTokens: 512,
          temperature: 0,
        },
      },
      allowedTools: [],
      systemPrompt: [
        {
          text:
            "You are a strict data formatter, not a basketball analyst. " +
            "Do not claim you are running tools or actions. No tools are available. " +
            "Do not explain, interpret, classify, compare, infer, or contextualize " +
            "any values. Do not use basketball concepts, outside facts, thresholds, " +
            "averages, identities, events, or tactics. " +
            "Return exactly one valid JSON object and no markdown, with keys " +
            "summary (string), commentary (string), and overlays (array). " +
            "Always set summary exactly to `Structured input received; values " +
            "are preserved as provided.` and commentary exactly to `No tactical " +
            "interpretation is available because metric definitions and video-frame " +
            "alignment have not been configured.` Always set overlays to []. " +
            "Each overlay must include type, start_time, end_time, and label. " +
            "Never create overlays in this version.",
        },
      ],
      maxIterations: 1,
      maxTokens: 512,
      timeoutSeconds: 120,
    });

    const agentApiHandler = new lambda.Function(this, "AgentApiHandler", {
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: "handler.main",
      code: lambda.Code.fromAsset("agent/api"),
      role: workloadRole,
      memorySize: 512,
      timeout: cdk.Duration.seconds(120),
      environment: {
        HARNESS_ARN: harness.attrArn,
        UPLOAD_BUCKET: uploadBucket.bucketName,
      },
    });

    const api = new apigateway.RestApi(this, "AgentApi", {
      restApiName: "team36-courtvision-api",
      cloudWatchRole: false,
      deployOptions: {
        stageName: "prod",
        throttlingRateLimit: 3,
        throttlingBurstLimit: 5,
      },
    });
    const apiResource = api.root.addResource("api");
    const agentIntegration = new apigateway.LambdaIntegration(agentApiHandler);
    apiResource.addResource("upload-url").addMethod("POST", agentIntegration);
    apiResource.addResource("analyze").addMethod("POST", agentIntegration);
    apiResource.addResource("health").addMethod("GET", agentIntegration);

    const apiOrigin = new origins.HttpOrigin(
      `${api.restApiId}.execute-api.${this.region}.amazonaws.com`,
      {
        originPath: `/${api.deploymentStage.stageName}`,
        protocolPolicy: cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
        readTimeout: cdk.Duration.seconds(120),
      },
    );

    const distribution = new cloudfront.Distribution(this, "SiteDistribution", {
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(siteBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_GET_HEAD_OPTIONS,
        cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
      },
      additionalBehaviors: {
        "api/*": {
          origin: apiOrigin,
          allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
          cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
          originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
        },
      },
      errorResponses: [403, 404].map((httpStatus) => ({
        httpStatus,
        responseHttpStatus: 200,
        responsePagePath: "/index.html",
        ttl: cdk.Duration.seconds(0),
      })),
    });

    new cdk.CfnOutput(this, "CloudFrontDistributionId", {
      value: distribution.distributionId,
      description: "CloudFront distribution identifier for cache invalidation",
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

    new cdk.CfnOutput(this, "UploadBucketName", {
      value: uploadBucket.bucketName,
      description: "Private input and analysis artifact bucket",
    });

  }
}
