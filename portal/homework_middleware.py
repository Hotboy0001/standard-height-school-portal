from django.http import HttpResponse


class HomeworkUploadLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (request.method == "POST" and request.path.startswith(("/portal/student-profiles/", "/portal/biodata/"))
                and request.content_type == "multipart/form-data"):
            try:
                size = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                return HttpResponse("Invalid upload size.", status=400)
            if size > 2 * 1024 * 1024 + 256 * 1024:
                return HttpResponse("Profile upload exceeds the 2 MB limit.", status=413)
        if (request.method == "POST" and request.path.startswith("/portal/homework/")
                and "/student/" in request.path and request.content_type == "multipart/form-data"):
            try:
                size = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                return HttpResponse("Invalid upload size.", status=400)
            if size > 5 * 1024 * 1024 + 256 * 1024:
                return HttpResponse("Homework upload exceeds the 5 MB limit.", status=413)
        return self.get_response(request)
