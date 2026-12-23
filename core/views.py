import json
import logging
import subprocess
from pathlib import Path
from uuid import uuid4
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from .forms import ContactRequestForm, SoporteWebForm


logger = logging.getLogger(__name__)


def notify_contact_request(contact_id):
    try:
        sent = send_mail(
            f"Nueva consulta TG Technology #{contact_id}",
            f"Se recibió la consulta #{contact_id}. Puedes revisarla en el panel de administración.",
            settings.DEFAULT_FROM_EMAIL,
            [settings.CONTACT_NOTIFICATION_EMAIL],
        )
        if sent != 1:
            logger.error("No se envió el aviso de la consulta %s", contact_id)
    except Exception:
        logger.exception("Falló el envío del aviso de la consulta %s", contact_id)


def notify_contact_whatsapp(contact_id):
    config = settings.CONTACT_WHATSAPP
    if not all(config.values()):
        return

    payload = {
        "messaging_product": "whatsapp",
        "to": config["recipient"],
        "type": "template",
        "template": {
            "name": config["template"],
            "language": {"code": config["language"]},
            "components": [{
                "type": "body",
                "parameters": [{"type": "text", "text": str(contact_id)}],
            }],
        },
    }
    request = Request(
        f"https://graph.facebook.com/{config['version']}/{config['phone_id']}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config['token']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=5) as response:
            if not json.load(response).get("messages"):
                logger.error("WhatsApp no confirmó el aviso de la consulta %s", contact_id)
    except (OSError, ValueError) as exc:
        logger.error("Falló el aviso de WhatsApp para la consulta %s (%s)", contact_id, type(exc).__name__)


def home(request):
    from .tarifario import POR_CODIGO, TARIFARIO

    grupos = [
        (nombre, [i for i in TARIFARIO if i["area"] == area])
        for area, nombre in [
            ("Paquete", "Paquetes"), ("Plan", "Planes mensuales"),
            ("Consultoría", "Consultoría tecnológica"), ("Desarrollo", "Desarrollo web y sistemas"),
            ("Análisis", "Análisis de datos"), ("Soporte", "Soporte"),
            ("Infraestructura", "Hosting y dominio"),
        ]
    ]
    if request.method == "POST":
        form = ContactRequestForm(request.POST)
        wants_json = request.headers.get("Accept") == "application/json"

        if form.is_valid():
            contact = form.save()
            transaction.on_commit(lambda: notify_contact_request(contact.pk), robust=True)
            transaction.on_commit(lambda: notify_contact_whatsapp(contact.pk), robust=True)

            if wants_json:
                return JsonResponse({"saved": True}, status=201)

            messages.success(
                request,
                (
                    "Gracias por contarnos sobre tu proyecto. Revisaremos tu solicitud "
                    "y te contactaremos para conversar sobre los próximos pasos."
                ),
                extra_tags="contact-confirmation",
            )

            return redirect(f"{reverse('core:home')}#inicio")
        if wants_json:
            return JsonResponse({"errors": form.errors.get_json_data()}, status=422)
    else:
        elegido = POR_CODIGO.get(request.GET.get("cotizar"))
        inicial = {}
        if elegido:
            inicial = {
                "service": elegido["servicio"],
                "message": f"Me interesa {elegido['nombre']} ({elegido['codigo']}, "
                           f"{elegido['clp']} por {elegido['unidad'].lower()}). ",
            }
        form = ContactRequestForm(initial=inicial)

    return render(
        request,
        "core/home.html",
        {
            "contact_form": form,
            "grupos": grupos,
        },
    )

def soporte(request):
    if request.method == "POST":
        form = SoporteWebForm(request.POST)
        if form.is_valid():
            crm = Path(settings.TG_SUPPORT_CRM_DIR)
            try:
                result = subprocess.run(
                    [str(crm / ".venv" / "Scripts" / "python.exe"), "-X", "utf8", "-B",
                     str(crm / "manage.py"), "registrar_soporte_web", "--skip-checks"],
                    cwd=crm,
                    input=json.dumps(form.cleaned_data, default=str),
                    encoding="utf-8",
                    capture_output=True,
                    check=True,
                    timeout=60,
                )
                respuesta = json.loads(result.stdout)
                if respuesta.get("error") == "cliente_no_reconocido":
                    form.add_error(
                        "correo",
                        "Usa el correo registrado como cliente. Si necesitas actualizarlo, contáctanos.",
                    )
                    return render(request, "core/soporte.html", {"form": form})
                codigo = respuesta["codigo"]
            except (OSError, subprocess.SubprocessError, ValueError, KeyError):
                logger.warning("El CRM local no confirmó el ticket de soporte")
                form.add_error(None, "No pudimos confirmar el ticket. Intenta nuevamente.")
            else:
                messages.success(request, f"Recibimos tu solicitud de soporte. Tu número de ticket es {codigo}.")
                return redirect("core:soporte")
    else:
        form = SoporteWebForm(initial={"referencia": uuid4()})
    return render(request, "core/soporte.html", {"form": form})
