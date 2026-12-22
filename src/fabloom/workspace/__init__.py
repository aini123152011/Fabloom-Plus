"""安装、更新与维护工作区客户端及技能。"""

from .manager import (
    MANIFEST,
    Agents,
    All,
    Managed,
    Manifest,
    Workspace,
    install_skill_files,
    installed_agents,
    list_agents,
    repair,
    setup,
    skills_list,
    status,
    uninstall,
    update,
)
from .resources import skill_files, skill_root

__all__ = [
    "Agents",
    "All",
    "MANIFEST",
    "Managed",
    "Manifest",
    "Workspace",
    "install_skill_files",
    "installed_agents",
    "list_agents",
    "repair",
    "setup",
    "skill_files",
    "skill_root",
    "skills_list",
    "status",
    "uninstall",
    "update",
]
