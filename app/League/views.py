import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from graphql import graphql_sync

from .graphql_api import schema


@csrf_exempt
@require_POST
def graphql_view(request):
    if request.content_type != "application/json":
        return JsonResponse({"errors": [{"message": "Send a JSON request."}]}, status=415)
    try:
        body = json.loads(request.body)
    except (ValueError, UnicodeError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("query"), str):
        return JsonResponse({"errors": [{"message": "Provide a GraphQL query string."}]}, status=400)
    variables = body.get("variables")
    operation = body.get("operationName")
    if (variables is not None and not isinstance(variables, dict)) or (
        operation is not None and not isinstance(operation, str)
    ):
        return JsonResponse({"errors": [{"message": "Invalid variables or operationName."}]}, status=400)
    result = graphql_sync(schema, body["query"], variable_values=variables, operation_name=operation)
    return JsonResponse(result.formatted)
