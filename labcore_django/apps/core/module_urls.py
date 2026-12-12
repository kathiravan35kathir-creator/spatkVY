from django.urls import path
from .views import module_placeholder

def placeholder_patterns(name, description, active):
    return [path("", module_placeholder, {"module_name": name, "description": description, "active_module": active}, name="index")]
