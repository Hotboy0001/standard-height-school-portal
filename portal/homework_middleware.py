from django.http import HttpResponse


class UploadLimitMiddleware:
    """Reject declared oversized multipart bodies before CSRF parses them."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if request.method == "POST" and request.content_type == "multipart/form-data":
            limit = None
            if path.startswith(("/portal/student-profiles/", "/portal/biodata/",
                                "/admissions/apply/", "/admissions/correct/",
                                "/portal/admissions/new/", "/portal/report-signatures/",
                                "/portal/report-branding/")):
                limit = 2 * 1024 * 1024
            elif path.startswith("/portal/homework/") and "/student/" in path:
                limit = 5 * 1024 * 1024
            elif path.startswith("/portal/marks/") and "/upload/" in path:
                limit = 65536
            if limit is not None:
                try:
                    size = int(request.META.get("CONTENT_LENGTH") or 0)
                except ValueError:
                    return HttpResponse("Invalid upload size.", status=400)
                if size < 0:
                    return HttpResponse("Invalid upload size.", status=400)
                if size > limit + 256 * 1024:
                    return HttpResponse("Upload exceeds the allowed size.", status=413)
        return self.get_response(request)


HomeworkUploadLimitMiddleware = UploadLimitMiddleware
