#!/usr/bin/env node
import * as cdk from "aws-cdk-lib";
import { BroadcastCodeStack } from "../lib/broadcast-code-stack";

const app = new cdk.App();

new BroadcastCodeStack(app, "BroadcastCodeStack", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: "us-east-1",
  },
  description: "Team36 NBA x AWS Hackathon web delivery stack",
});

