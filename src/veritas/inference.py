"""Inference residency guardrails and model lifecycle energy accounting."""

from __future__ import annotations

from dataclasses import dataclass


class CpuOffloadViolationError(RuntimeError):
    """Raised when CPU offloading is requested or detected in controlled GPU experiments."""


class VramBudgetError(RuntimeError):
    """Raised when model memory exceeds the configured GPU VRAM ceiling."""


@dataclass(frozen=True)
class InferenceConfig:
    """Configuration for controlled local model inference."""

    model_id: str
    precision: str
    max_vram_gib: float = 14.0
    allow_cpu_offload: bool = False
    measure_load_unload_energy: bool = True


@dataclass(frozen=True)
class ModelLifecycleEnergy:
    """Explicit accounting for load, inference, and unload energy."""

    load_energy_j: float
    inference_energy_j: float
    unload_energy_j: float

    @property
    def total_energy_j(self) -> float:
        return self.load_energy_j + self.inference_energy_j + self.unload_energy_j


def check_vram_residency(
    config: InferenceConfig,
    measured_vram_gib: float,
    cpu_offload_detected: bool = False,
) -> None:
    """Enforce non-negotiable residency rules: no silent CPU offload and bounded VRAM."""
    if not config.allow_cpu_offload and cpu_offload_detected:
        raise CpuOffloadViolationError(
            f"Silent CPU offloading detected for model {config.model_id} ({config.precision}). "
            "Controlled GPU experiments forbid CPU offloading."
        )
    if measured_vram_gib > config.max_vram_gib:
        raise VramBudgetError(
            f"Model {config.model_id} ({config.precision}) used {measured_vram_gib:.2f} GiB VRAM, "
            f"exceeding limit {config.max_vram_gib:.2f} GiB."
        )


class InferenceEngine:
    """Day 1 inference interface enforcing residency and lifecycle energy measurement."""

    def __init__(self, config: InferenceConfig) -> None:
        if config.allow_cpu_offload:
            raise CpuOffloadViolationError(
                "allow_cpu_offload=True is prohibited in controlled GPU experiments."
            )
        self.config = config

    def generate(self, prompt: str, max_tokens: int = 512) -> str:
        """Generate a candidate proof step. Must be backed by a real local runtime."""
        raise NotImplementedError(
            "No local inference backend wired yet. Configure vLLM/llama.cpp/transformers "
            "on the RTX 4080 SUPER workstation before running E00 inference."
        )

