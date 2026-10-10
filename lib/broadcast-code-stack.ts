import * as cdk from "aws-cdk-lib";
import * as bedrockagentcore from "aws-cdk-lib/aws-bedrockagentcore";
import * as apigateway from "aws-cdk-lib/aws-apigateway";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as iam from "aws-cdk-lib/aws-iam";
import * as lambda from "aws-cdk-lib/aws-lambda";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as sfn from "aws-cdk-lib/aws-stepfunctions";
import * as tasks from "aws-cdk-lib/aws-stepfunctions-tasks";
import { Platform } from "aws-cdk-lib/aws-ecr-assets";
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
        { expiration: cdk.Duration.days(30), prefix: "runs/" },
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

    // Storyboard agent (PLAN stage 9). Separate from the formatter harness above so /api/analyze
    // keeps its exact safe-output contract. Facts-only prompting; the worker validates every number.
    const storyboardHarness = new bedrockagentcore.CfnHarness(this, "StoryboardAgentHarness", {
      harnessName: "team36_storyboard_agent",
      executionRoleArn: `arn:aws:iam::${this.account}:role/NBAHackathonWorkloadRole`,
      model: {
        bedrockModelConfig: {
          modelId: "global.anthropic.claude-sonnet-4-6",
          maxTokens: 4096,
          temperature: 0.2,
        },
      },
      allowedTools: [],
      systemPrompt: [
        {
          text:
            "You are an NBA broadcast tactical storyteller. You explain one possession to fans using ONLY " +
            "the facts in the user's message. You never invent statistics, names, outcomes or context. " +
            "You reply with exactly the JSON the user asks for and nothing else.",
        },
      ],
      maxIterations: 1,
      maxTokens: 4096,
      timeoutSeconds: 300,
    });

    // Vision worker: one container image, one stage per invocation (services/worker/handler.py).
    // arm64 so the image builds natively on Apple-silicon laptops; 10 GB gives 6 vCPUs.
    const workerFn = new lambda.DockerImageFunction(this, "VisionWorker", {
      code: lambda.DockerImageCode.fromImageAsset("services/worker", { platform: Platform.LINUX_ARM64 }),
      architecture: lambda.Architecture.ARM_64,
      role: workloadRole,
      memorySize: 10240,
      ephemeralStorageSize: cdk.Size.gibibytes(10),
      timeout: cdk.Duration.minutes(15),
      environment: {
        ARTIFACT_BUCKET: uploadBucket.bucketName,
        STORYBOARD_HARNESS_ARN: storyboardHarness.attrArn,
      },
    });

    const stage = (name: string) =>
      new tasks.LambdaInvoke(this, `Stage-${name}`, {
        lambdaFunction: workerFn,
        payload: sfn.TaskInput.fromObject({
          stage: name,
          run_id: sfn.JsonPath.stringAt("$.run_id"),
          video_key: sfn.JsonPath.stringAt("$.video_key"),
        }),
        resultPath: sfn.JsonPath.DISCARD,
        retryOnServiceExceptions: true,
      });
    const normalizeStage = stage("normalize");
    const courtStage = stage("court");
    const identifyStage = stage("identify");
    const reviewStage = stage("review_render");
    const eventsStage = stage("events");
    const storyboardStage = stage("storyboard");
    const renderStage = stage("render");
    // Human-in-the-loop: wait until the court points are submitted via PUT /api/jobs/{id}/court-points.
    const awaitCourtPoints = new tasks.LambdaInvoke(this, "AwaitCourtPoints", {
      lambdaFunction: workerFn,
      integrationPattern: sfn.IntegrationPattern.WAIT_FOR_TASK_TOKEN,
      payload: sfn.TaskInput.fromObject({
        stage: "await_court_points",
        run_id: sfn.JsonPath.stringAt("$.run_id"),
        task_token: sfn.JsonPath.taskToken,
      }),
      taskTimeout: sfn.Timeout.duration(cdk.Duration.hours(3)),
      resultPath: sfn.JsonPath.DISCARD,
    });
    normalizeStage
      .next(stage("segments"))
      .next(stage("track"))
      .next(awaitCourtPoints)
      .next(courtStage)
      .next(identifyStage)
      .next(reviewStage)
      .next(eventsStage)
      .next(stage("data_join"))
      .next(stage("metrics"))
      .next(storyboardStage)
      .next(stage("voice"))
      .next(renderStage)
      .next(stage("publish"))
      .next(new sfn.Succeed(this, "PipelineDone"));
    const startAt = new sfn.Choice(this, "StartAt")
      .when(sfn.Condition.stringEquals("$.start_at", "court"), courtStage)
      .when(sfn.Condition.stringEquals("$.start_at", "identify"), identifyStage)
      .when(sfn.Condition.stringEquals("$.start_at", "review_render"), reviewStage)
      .when(sfn.Condition.stringEquals("$.start_at", "events"), eventsStage)
      .when(sfn.Condition.stringEquals("$.start_at", "storyboard"), storyboardStage)
      .when(sfn.Condition.stringEquals("$.start_at", "render"), renderStage)
      .otherwise(normalizeStage);
    const pipeline = new sfn.StateMachine(this, "VisionPipeline", {
      stateMachineName: "team36-courtvision-pipeline",
      definitionBody: sfn.DefinitionBody.fromChainable(startAt),
      role: workloadRole,
      timeout: cdk.Duration.hours(4),
    });

    const agentApiHandler = new lambda.Function(this, "AgentApiHandler", {
      runtime: lambda.Runtime.PYTHON_3_12,
      handler: "handler.main",
      code: lambda.Code.fromAsset("agent/api", { exclude: ["**/__pycache__/**", "**/*.pyc"] }),
      role: workloadRole,
      memorySize: 512,
      timeout: cdk.Duration.seconds(120),
      environment: {
        HARNESS_ARN: harness.attrArn,
        UPLOAD_BUCKET: uploadBucket.bucketName,
        STATE_MACHINE_ARN: pipeline.stateMachineArn,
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
    const jobs = apiResource.addResource("jobs");
    jobs.addMethod("POST", agentIntegration);
    jobs.addResource("{proxy+}").addMethod("ANY", agentIntegration);

    const apiOrigin = new origins.HttpOrigin(
      `${api.restApiId}.execute-api.${this.region}.amazonaws.com`,
      {
        originPath: `/${api.deploymentStage.stageName}`,
        protocolPolicy: cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
        readTimeout: cdk.Duration.seconds(120),
      },
    );
    const reviewBehavior: cloudfront.BehaviorOptions = {
      origin: origins.S3BucketOrigin.withOriginAccessControl(uploadBucket),
      viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
      allowedMethods: cloudfront.AllowedMethods.ALLOW_GET_HEAD,
      cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
    };

    const distribution = new cloudfront.Distribution(this, "SiteDistribution", {
      defaultRootObject: "index.html",
      defaultBehavior: {
        origin: origins.S3BucketOrigin.withOriginAccessControl(siteBucket),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_GET_HEAD_OPTIONS,
        cachePolicy: cloudfront.CachePolicy.CACHING_OPTIMIZED,
      },
      additionalBehaviors: {
        // Expose only review assets, never run metadata, task tokens, or normalized footage.
        "runs/*/debug.mp4": reviewBehavior,
        "runs/*/identities.json": reviewBehavior,
        "runs/*/homography.json": reviewBehavior,
        "runs/*/frames/*.jpg": reviewBehavior,
        "runs/*/final.mp4": reviewBehavior,
        "runs/*/captions.vtt": reviewBehavior,
        "runs/*/poster.jpg": reviewBehavior,
        "runs/*/analysis.json": reviewBehavior,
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

    new cdk.CfnOutput(this, "StoryboardHarnessArn", {
      value: storyboardHarness.attrArn,
      description: "AgentCore storyboard agent",
    });

    new cdk.CfnOutput(this, "PipelineArn", {
      value: pipeline.stateMachineArn,
      description: "Step Functions vision pipeline",
    });

    new cdk.CfnOutput(this, "UploadBucketName", {
      value: uploadBucket.bucketName,
      description: "Private input and analysis artifact bucket",
    });

  }
}
