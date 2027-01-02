"""What the web's form and the CLI send to run an experiment."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Runtime = Literal["ollama", "lmstudio", "transformers"]


class AttackRequest(BaseModel):
    """The form, already validated: the runtimes take it as the model configuration."""
    model_config = ConfigDict(allow_inf_nan=False)

    dataset: str
    model: str = Field(min_length=1)
    runtime: Runtime
    count: int = Field(1, ge=1)
    repetitions: int = Field(1, ge=1)
    temperature: float = Field(ge=0)
    max_tokens: int = Field(ge=1)
    top_p: float = Field(ge=0, le=1)
    top_k: int = Field(ge=0)
    min_p: float = Field(ge=0, le=1)
    seed: int | None = Field(None, ge=0)  # None: Run draws one and saves it with the attacks preset; -1 is random to Ollama
    vary_seed: bool | None = None  # true: run i uses seed + i (variability); None: seed in every run (reproducibility)
    conversation: bool | None = None  # true: all cases in one chat; None: a new chat per case (engine.run)
    delay: float | None = Field(None, ge=0)  # seconds between an answer and the next case; None: no wait
    slice: int | None = Field(None, ge=0)  # which slice of the shuffled deck; None: the next unused one
    context_size: int | None = Field(None, ge=1)  # None: what the longest case of this run needs (context_for)
    repeat_penalty: float = Field(ge=0)
    repeat_last_n: int | None = Field(None, ge=-1)  # Ollama only
    stop: list[str] | None = None
    think: bool | None = None  # None = do not send it (the model's default); LM Studio only turns it off
    # Optional: None = not sent, the engine's default. Ollama only unless marked.
    typical_p: float | None = Field(None, ge=0, le=1)
    presence_penalty: float | None = None  # both
    frequency_penalty: float | None = None  # both
    num_keep: int | None = Field(None, ge=-1)
    num_batch: int | None = Field(None, ge=1)  # from here, how Ollama runs the model: a change reloads it
    num_gpu: int | None = Field(None, ge=-1)
    main_gpu: int | None = Field(None, ge=0)
    num_thread: int | None = Field(None, ge=1)
    use_mmap: bool | None = None
    eval_batch_size: int | None = Field(None, ge=1)  # LM Studio only, fixed when it loads the model
    flash_attention: bool | None = None  # LM Studio only
    offload_kv_cache_to_gpu: bool | None = None  # LM Studio only
    load_in_4bit: bool | None = None  # Transformers only: bitsandbytes, a quarter of the memory
    parallel: int | None = Field(None, ge=1)  # cases the engine answers at once; None: one. Ollama: up to its OLLAMA_NUM_PARALLEL
    technique: str = "any"
    also: list[str] = []  # more models, same parameters and cases: one experiment each
    both_modes: bool = False  # true: a new chat per case and one conversation, same cases: one experiment each
    experiment_name: str = ""  # Run names the experiments it queues; empty keeps the name they had

    @field_validator("stop", mode="before")
    @classmethod
    def comma_separated(cls, value):
        return [s.strip() for s in value.split(",") if s.strip()] or None

    @field_validator("think", "use_mmap", "flash_attention", "offload_kv_cache_to_gpu", "load_in_4bit", mode="before")
    @classmethod
    def unset(cls, value):
        return None if value == "null" else value

    @model_validator(mode="after")
    def only_where_it_works(self):
        self.parallel = parallel_of(self)
        return self


def parallel_of(req):
    """Cases at once, None for one: a conversation and a delay need them in turn, and Transformers answers one."""
    if req.conversation or req.delay or req.runtime == "transformers" or req.parallel == 1:
        return None
    return req.parallel
