output "region" {
  value = var.region
}
output "table_name" {
  value = aws_dynamodb_table.results.name
}
output "state_machine_arn" {
  value = aws_sfn_state_machine.workflow.arn
}
output "function_name" {
  value = aws_lambda_function.worker.function_name
}
output "log_group_name" {
  value = aws_cloudwatch_log_group.worker.name
}
output "worker_role_name" {
  value = aws_iam_role.worker.name
}
output "workflow_role_name" {
  value = aws_iam_role.workflow.name
}
output "worker_policy_name" {
  value = aws_iam_role_policy.worker.name
}
output "workflow_policy_name" {
  value = aws_iam_role_policy.workflow.name
}
