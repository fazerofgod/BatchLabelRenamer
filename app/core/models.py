from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Dict, Tuple


@dataclass
class ReleaseSummary:
    id: int
    title: str
    artist: str
    year: Optional[int]
    catno: Optional[str]
    thumb_url: Optional[str] = None
    normalized_key: str = ""


@dataclass
class TrackInfo:
    position: str
    title: str
    duration: Optional[str] = None
    index: int = 0


@dataclass
class ReleaseDetails:
    id: int
    title: str
    artist: str
    year: Optional[int]
    catno: Optional[str]
    tracklist: List[TrackInfo] = field(default_factory=list)
    thumb_url: Optional[str] = None


@dataclass
class RenameProposal:
    proposals: List[str]
    chosen_index: int = 0

    @property
    def chosen(self) -> str:
        if not self.proposals:
            return ""
        return self.proposals[self.chosen_index]


@dataclass
class FolderItem:
    path: Path
    current_name: str
    matched_release: Optional[ReleaseSummary] = None
    folder_proposal: Optional[RenameProposal] = None
    track_files: List[Path] = field(default_factory=list)
    track_proposals: Dict[Path, RenameProposal] = field(default_factory=dict)
    cover_image: Optional[object] = None  # PhotoImage à runtime
    history: List[Tuple[Path, Path]] = field(default_factory=list)  # (src, dst)

    def has_pending_changes(self) -> bool:
        folder_diff = (
            self.folder_proposal is not None
            and self.folder_proposal.chosen
            and self.folder_proposal.chosen != self.current_name
        )
        track_diff = any(
            rp.chosen and p.name != rp.chosen for p, rp in self.track_proposals.items()
        )
        return folder_diff or track_diff


@dataclass
class MemoryModel:
    last_parent_dir: Optional[str] = None
    recent_labels: List[str] = field(default_factory=list)
    app_name: str = "Discogs Label Renamer"
    architecture: str = "modulaire"
    stack: str = "Python"
    target_os: str = "cross"
    mode: str = "upload & install"
