"""Reindexa os documentos da base de conhecimento (re-extracção, segmentação e embeddings).

Uso típico após configurar o provider de embeddings em `/knowledge/embeddings/`:

    python manage.py reindex_knowledge
    python manage.py reindex_knowledge --tenant 3
    python manage.py reindex_knowledge --only-failed
"""

from django.core.management.base import BaseCommand, CommandError

from apps.knowledge import services
from apps.knowledge.models import KnowledgeDocument
from apps.tenants.context import tenant_context
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = (
        "Reprocessa todos os documentos de conhecimento (extracção, segmentação e "
        "embeddings). Usa após configurar o provider em /knowledge/embeddings/."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            type=int,
            help="ID do tenant (por omissão: todos os tenants).",
        )
        parser.add_argument(
            "--only-failed",
            action="store_true",
            help="Só documentos com falha ou ainda por indexar (ignora os 'Pronto').",
        )

    def handle(self, *args, **options):
        tenants = Tenant._default_manager.all().order_by("id")
        if options.get("tenant"):
            tenants = tenants.filter(pk=options["tenant"])
            if not tenants.exists():
                raise CommandError(f"Tenant {options['tenant']} nao encontrado.")

        ready = failed = 0
        for tenant in tenants:
            with tenant_context(tenant):
                documents = KnowledgeDocument.objects.filter(tenant=tenant).order_by("id")
                if options.get("only_failed"):
                    documents = documents.exclude(
                        processing_status=KnowledgeDocument.ProcessingStatus.READY
                    )
                total = documents.count()
                if not total:
                    continue
                self.stdout.write(f"Tenant {tenant.pk} ({tenant.name}): {total} documento(s)")
                for document in documents:
                    try:
                        result = services.process_document(
                            tenant=tenant, document=document
                        )
                    except Exception as exc:  # noqa: BLE001 - o comando tem de continuar
                        failed += 1
                        self.stderr.write(f"  [erro] {document.title}: {exc}")
                        continue
                    if result.processing_status == KnowledgeDocument.ProcessingStatus.READY:
                        ready += 1
                        self.stdout.write(
                            f"  [ok] {result.title} -> {result.chunk_count} chunk(s)"
                        )
                    else:
                        failed += 1
                        self.stderr.write(
                            f"  [falhou] {result.title}: "
                            f"{result.error_message or result.processing_status}"
                        )

        summary = f"Reindexacao concluida: {ready} pronto(s), {failed} falha(s)."
        if failed:
            self.stdout.write(summary)
            raise CommandError(
                f"{failed} documento(s) falharam. Confirma o provider em "
                "/knowledge/embeddings/ e o erro de cada documento (KB -> documento)."
            )
        self.stdout.write(self.style.SUCCESS(summary))
