"""
Import the teams of a contest from a CSV file (check, then import). See
display.services.team_file_import for the rules; this only adds the endpoints to ContestViewSet.
"""

import hashlib

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions as drf_exceptions
from rest_framework import permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from display.permissions import ContestModificationPermissions
from display.services import team_file_import

_FILE_REQUEST = inline_serializer(
    "TeamsFileUpload", fields={"file": serializers.FileField(help_text="The CSV file (UTF-8), at most 1 MB.")}
)
_IMPORT_REQUEST = inline_serializer(
    "TeamsFileImportUpload",
    fields={
        "file": serializers.FileField(help_text="The same CSV file that was checked."),
        "fingerprint": serializers.CharField(help_text="The fingerprint returned by the check of this file."),
    },
)
_ROW = inline_serializer(
    "TeamsFileRow",
    fields={
        "row": serializers.IntegerField(help_text="Row number as seen in the spreadsheet (the header is row 1)."),
        "pilot_name": serializers.CharField(),
        "copilot_name": serializers.CharField(),
        "status": serializers.ChoiceField(choices=["ready", "already_registered", "imported", "error"]),
        "errors": serializers.ListField(child=serializers.CharField()),
        "notices": serializers.ListField(child=serializers.CharField()),
        "plan": serializers.DictField(
            help_text="What will be created or reused: team, pilot, copilot, aircraft, club."
        ),
    },
    many=True,
)
_SUMMARY = inline_serializer(
    "TeamsFileSummary",
    fields={
        "total": serializers.IntegerField(),
        "ready": serializers.IntegerField(),
        "imported": serializers.IntegerField(),
        "already_registered": serializers.IntegerField(),
        "error": serializers.IntegerField(),
    },
)
_RESPONSE = inline_serializer(
    "TeamsFileResult",
    fields={
        "summary": _SUMMARY,
        "file_notices": serializers.ListField(child=serializers.CharField()),
        "rows": _ROW,
        "fingerprint": serializers.CharField(
            help_text="SHA-256 of the checked file; send it as the 'fingerprint' field when importing."
        ),
    },
)


class ContestTeamsFileImportMixin:
    def _parse_upload(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise drf_exceptions.ValidationError({"file": "Choose a CSV file to upload."})
        if upload.size > team_file_import.MAX_FILE_BYTES:
            raise drf_exceptions.ValidationError(
                {"file": f"The file is larger than {team_file_import.MAX_FILE_BYTES // 1024 // 1024} MB."}
            )
        content = upload.read(team_file_import.MAX_FILE_BYTES + 1)
        try:
            return team_file_import.parse_team_file(upload.name, content), hashlib.sha256(content).hexdigest()
        except team_file_import.TeamFileError as exc:
            raise drf_exceptions.ValidationError({"file": str(exc)})

    @staticmethod
    def _payload(parsed, results, fingerprint):
        return {
            "fingerprint": fingerprint,
            "summary": team_file_import.summarise(results),
            "file_notices": parsed.notices,
            "rows": [result.as_dict() for result in results],
        }

    @extend_schema(
        request={"multipart/form-data": _FILE_REQUEST},
        responses={200: _RESPONSE},
        description=(
            "Dry run of a team file import: reads the CSV and reports per row what would happen. "
            "Changes nothing. Same permission as adding a team by hand."
        ),
    )
    @action(
        detail=True,
        methods=["POST"],
        parser_classes=[MultiPartParser, FormParser],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def check_teams_file(self, request, *args, **kwargs):
        contest = self.get_object()
        parsed, fingerprint = self._parse_upload(request)
        return Response(self._payload(parsed, team_file_import.check_rows(contest, parsed), fingerprint))

    @extend_schema(
        request={"multipart/form-data": _IMPORT_REQUEST},
        responses={200: _RESPONSE, 409: OpenApiTypes.OBJECT},
        description=(
            "Imports the teams of a CSV file. The file is read and validated again here (nothing from an "
            "earlier check is trusted); every ready row becomes a team in its own transaction, the other rows "
            "are skipped and listed with their reason. Fails with 400 when no row is ready and with 409 when the file is not the one that was checked (fingerprint)."
        ),
    )
    @action(
        detail=True,
        methods=["POST"],
        parser_classes=[MultiPartParser, FormParser],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def import_teams_file(self, request, *args, **kwargs):
        contest = self.get_object()
        parsed, fingerprint = self._parse_upload(request)
        expected = str(request.data.get("fingerprint", "")).strip().lower()
        if not expected:
            raise drf_exceptions.ValidationError(
                {"fingerprint": "The fingerprint of the checked file is missing. Check the file again."}
            )
        if expected != fingerprint:
            return Response(
                {"file": "This is not the file that was checked. Check the file again before importing."},
                status=status.HTTP_409_CONFLICT,
            )
        checked = team_file_import.check_rows(contest, parsed)
        if not any(result.status == "ready" for result in checked):
            return Response(
                {"file": "No row in the file is ready to import. Run the check and fix the rows listed."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        results = team_file_import.import_rows(contest, checked)
        return Response(self._payload(parsed, results, fingerprint))

    @extend_schema(request=None, responses={(200, "text/csv"): OpenApiTypes.BINARY})
    @action(
        detail=True,
        methods=["GET"],
        permission_classes=[permissions.IsAuthenticated & ContestModificationPermissions],
    )
    def teams_file_template(self, request, *args, **kwargs):
        self.get_object()
        response = HttpResponse("﻿" + team_file_import.TEMPLATE_CSV, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="teams_template.csv"'
        return response
