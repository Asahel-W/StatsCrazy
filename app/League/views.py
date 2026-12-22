import json
import logging

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from graphql import GraphQLError, execute_sync, parse, validate

from .graphql_api import schema


logger = logging.getLogger(__name__)


def format_graphql_errors(errors):
    formatted = []
    for error in errors:
        original = error.original_error
        if settings.PRODUCTION and original is not None and not isinstance(original, GraphQLError):
            logger.error("GraphQL resolver failed at %s (%s)", error.path, type(original).__name__)
            formatted.append({**error.formatted, "message": "The stats API could not complete this request."})
        else:
            formatted.append(error.formatted)
    return formatted


@csrf_exempt
@require_POST
def graphql_view(request):
    if request.content_type != "application/json":
        return JsonResponse({"errors": [{"message": "Send a JSON request."}]}, status=415)
    try:
        body = json.loads(request.body)
    except RequestDataTooBig:
        return JsonResponse({"errors": [{"message": "GraphQL request is too large."}]}, status=413)
    except (ValueError, UnicodeError, RecursionError):
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("query"), str):
        return JsonResponse({"errors": [{"message": "Provide a GraphQL query string."}]}, status=400)
    variables = body.get("variables")
    operation = body.get("operationName")
    if (variables is not None and not isinstance(variables, dict)) or (
        operation is not None and not isinstance(operation, str)
    ):
        return JsonResponse({"errors": [{"message": "Invalid variables or operationName."}]}, status=400)
    try:
        document = parse(body["query"], max_tokens=1000 if settings.PRODUCTION else None)
    except GraphQLError as error:
        return JsonResponse({"errors": [error.formatted]})
    except RecursionError:
        return JsonResponse({"errors": [{"message": "GraphQL query is nested too deeply."}]}, status=400)
    errors = validate(schema, document, max_errors=20)
    if errors:
        return JsonResponse({"errors": format_graphql_errors(errors)})
    result = execute_sync(
        schema, document, variable_values=variables, operation_name=operation,
        context_value={"resolver_budget": 300} if settings.PRODUCTION else None,
    )
    payload = result.formatted
    if result.errors:
        payload["errors"] = format_graphql_errors(result.errors)
    return JsonResponse(payload)
