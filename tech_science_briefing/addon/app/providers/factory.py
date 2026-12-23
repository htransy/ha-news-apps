"""Dựng bộ provider từ cấu hình."""

from __future__ import annotations

from ..config import Settings
from .base import LLMProvider, Providers, SearchProvider
from .http import HttpClient, SafeFetcher
from .llm import AnthropicLLM, GeminiLLM, OpenAILLM
from .papers import Arxiv, Crossref, EuropePMC, GitHubReleases
from .search import BraveSearch, FallbackSearch, TavilySearch


def _search(client: HttpClient, name: str, key: str) -> SearchProvider | None:
    if name == "none" or not key:
        return None
    return {"brave": BraveSearch, "tavily": TavilySearch}[name](client, key)


def _llm(client: HttpClient, s: Settings, name: str, key: str, model: str) -> LLMProvider | None:
    if name == "none" or not key or not model:
        return None
    if name == "anthropic":
        return AnthropicLLM(key, model, s.provider_retry_count)
    return {"openai": OpenAILLM, "gemini": GeminiLLM}[name](client, key, model)


class _RealProviders(Providers):
    client: HttpClient

    async def close(self) -> None:
        await super().close()
        await self.client.close()


def build_providers(s: Settings) -> Providers:
    if s.dry_run:
        from .mock import mock_free_providers, mock_providers
        return mock_free_providers() if s.free else mock_providers()
    client = HttpClient(s.source_fetch_timeout_seconds, s.provider_retry_count,
                        s.max_concurrent_fetches)
    search = _search(client, s.search_provider, s.search_api_key)
    backup = _search(client, s.search_fallback_provider, s.search_fallback_api_key)
    if search and backup:
        search = FallbackSearch(search, backup)
    llm = _llm(client, s, s.llm_provider, s.llm_api_key, s.llm_model)
    same = s.critic_provider == "same"
    critic = (_llm(client, s, s.llm_provider, s.llm_api_key, s.critic_model or s.llm_model)
              if same else _llm(client, s, s.critic_provider, s.critic_api_key, s.critic_model))
    fetcher = SafeFetcher(client)
    out = _RealProviders(
        search=search or backup, fetcher=fetcher,
        papers={"europepmc": EuropePMC(client), "arxiv": Arxiv(fetcher),
                "crossref": Crossref(client), "github": GitHubReleases(client)},
        llm=llm, critic=critic,
        critic_same_model=same and s.critic_model in ("", s.llm_model))
    out.client = client
    return out
