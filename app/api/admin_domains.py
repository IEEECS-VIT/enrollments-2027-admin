from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, status
from pydantic import AfterValidator

from app.admin import domains as service
from app.admin.errors import http_errors
from app.admin.schemas import (
    DomainDetailOut,
    DomainOut,
    DomainUpdate,
    DomainWrite,
    SubdomainOut,
    SubdomainWrite,
)
from app.auth.dependencies import read_or_god
from app.db.models import Domain, Subdomain
from app.db.repository import DomainsRepository
from app.dependencies import get_domains_repository

router = APIRouter(
    prefix="/admin",
    tags=["admin-domains"],
    dependencies=[Depends(read_or_god)],
)


def validate_catalog_path(code: str) -> str:
    if code != code.strip() or code in {".", ".."}:
        raise ValueError("Use a valid catalog code without leading or trailing spaces.")
    return code


CatalogCode = Annotated[str, Path(min_length=1, pattern=r"^[^#/]+$"), AfterValidator(validate_catalog_path)]


@router.get("/domains", response_model=list[DomainDetailOut], summary="List domains")
def list_domains_endpoint(
    domains: DomainsRepository = Depends(get_domains_repository),
) -> list[dict]:
    """Return all domains with their subdomains."""
    return service.list_domains(domains)


@router.post(
    "/domain",
    response_model=DomainOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a domain",
)
async def create_domain_endpoint(
    payload: DomainWrite,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> Domain:
    with http_errors():
        return service.create_domain(payload, domains)


@router.get(
    "/domain/{id}", response_model=DomainDetailOut, summary="Get a domain and subdomains"
)
async def get_domain_endpoint(
    id: CatalogCode,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> dict:
    with http_errors():
        return service.get_domain(id, domains)


@router.put("/domain/{id}", response_model=DomainOut, summary="Update a domain")
async def update_domain_endpoint(
    id: CatalogCode,
    payload: DomainUpdate,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> Domain:
    with http_errors():
        return service.update_domain(id, payload, domains)


@router.delete(
    "/domain/{id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a domain"
)
async def delete_domain_endpoint(
    id: CatalogCode,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> None:
    with http_errors():
        service.delete_domain(id, domains)


@router.post(
    "/domain/{id}/subdomain/{subdomain_id}",
    response_model=SubdomainOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a subdomain",
)
async def create_subdomain_endpoint(
    id: CatalogCode,
    subdomain_id: CatalogCode,
    payload: SubdomainWrite,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> Subdomain:
    with http_errors():
        return service.create_subdomain(id, subdomain_id, payload, domains)


@router.get(
    "/domain/{id}/subdomain/{subdomain_id}",
    response_model=SubdomainOut,
    summary="Get a subdomain",
)
async def get_subdomain_endpoint(
    id: CatalogCode,
    subdomain_id: CatalogCode,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> Subdomain:
    with http_errors():
        return service.get_subdomain(id, subdomain_id, domains)


@router.put(
    "/domain/{id}/subdomain/{subdomain_id}",
    response_model=SubdomainOut,
    summary="Update a subdomain",
)
async def update_subdomain_endpoint(
    id: CatalogCode,
    subdomain_id: CatalogCode,
    payload: SubdomainWrite,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> Subdomain:
    with http_errors():
        return service.update_subdomain(id, subdomain_id, payload, domains)


@router.delete(
    "/domain/{id}/subdomain/{subdomain_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a subdomain",
)
async def delete_subdomain_endpoint(
    id: CatalogCode,
    subdomain_id: CatalogCode,
    domains: DomainsRepository = Depends(get_domains_repository),
) -> None:
    with http_errors():
        service.delete_subdomain(id, subdomain_id, domains)
