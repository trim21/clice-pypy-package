import base64
import copy
import hashlib
import io
import re
import stat
import tarfile
import tomllib
import zipfile
from dataclasses import dataclass, field
from email.headerregistry import Address
from pathlib import Path, PurePosixPath
from typing import Any, cast

import httpx
import jinja2
import pydantic


@dataclass(kw_only=True, slots=True, frozen=True)
class Target:
    url: str
    tag: str | list[str]


@dataclass(kw_only=True, slots=True, frozen=True)
class Config:
    cmd: str
    readme_url: str
    source_url: str
    context: dict[str, str] = field(default_factory=dict[str, str])
    target: list[Target]


@dataclass(kw_only=True, slots=True, frozen=True)
class File:
    content: bytes
    executable: bool = False


def main():
    pyproject = load_pyproject()

    project = pyproject["tool"]["pack-binary"]["project"]

    config = pydantic.TypeAdapter(Config).validate_python(
        pyproject["tool"]["pack-binary"]
    )

    output = Path("dist")
    output.mkdir(exist_ok=True, parents=True)

    description = compose_readme(project, config)

    name = project["name"]
    version = project["version"]

    package_name_with_version = name.replace("-", "_") + "-" + version

    docs = package_docs(package_name_with_version, config)

    for target in config.target:
        url = jinja2.Template(target.url).render(**config.context)
        print("downloading", url)

        members = unpack(url, download(url))

        files = package_files(package_name_with_version, config.cmd, members)
        files.update(docs)

        dist_info_path = Path(package_name_with_version + ".dist-info")

        files[dist_info_path.joinpath("licenses", "LICENSE").as_posix()] = File(
            content=members[config.cmd + "/LICENSE"][0]
        )

        tags = target.tag if isinstance(target.tag, list) else [target.tag]
        full_tags = ["py3-none-" + t for t in tags]

        files[dist_info_path.joinpath("WHEEL").as_posix()] = File(
            content="\n".join(
                [
                    "Wheel-Version: 1.0",
                    "Generator: pack-binary (0.0.1)",
                    "Root-Is-Purelib: false",
                ]
                + ["Tag: {}".format(t) for t in full_tags]
                + [""]
            ).encode()
        )

        meta_file = "\n".join(generate_metadata(project, description)) + "\n"

        files[dist_info_path.joinpath("METADATA").as_posix()] = File(
            content=meta_file.encode()
        )

        records: list[tuple[str, str, str]] = []
        for path, file in files.items():
            records.append(
                (
                    path,
                    "sha256="
                    + base64.urlsafe_b64encode(hashlib.sha256(file.content).digest())
                    .rstrip(b"=")
                    .decode(),
                    str(len(file.content)),
                )
            )

        records.append((dist_info_path.joinpath("RECORD").as_posix(), "", ""))

        files[dist_info_path.joinpath("RECORD").as_posix()] = File(
            content="\n".join(",".join(record) for record in records).encode() + b"\n"
        )

        wheel_tag = "py3-none-" + ".".join(tags)
        wheel_name = "{}-{}.whl".format(package_name_with_version, wheel_tag)
        print("writing", wheel_name)
        with zipfile.ZipFile(output.joinpath(wheel_name), "w") as zf:
            for path, file in sorted(files.items()):
                info = zipfile.ZipInfo(path)
                info.external_attr = (
                    stat.S_IFREG | (0o755 if file.executable else 0o644)
                ) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with zf.open(info, "w") as dest:
                    dest.write(file.content)


def download(url: str) -> bytes:
    resp = httpx.get(url, follow_redirects=True)
    resp.raise_for_status()
    return resp.read()


RELATIVE_SRC = re.compile(r'(src=")(?!https?:)([^"]+")')


def compose_readme(project: dict[str, Any], config: Config) -> str:
    """The project's own notes, then the upstream README of the tagged release.

    The upstream README's relative links point into the repository, which a
    package index does not have, so they are made absolute against the raw
    file's own directory.
    """
    url = jinja2.Template(config.readme_url).render(**config.context)
    print("downloading", url)

    upstream = download(url).decode("utf8")
    raw_dir = url.rsplit("/", 1)[0] + "/"
    upstream = RELATIVE_SRC.sub(
        lambda match: match.group(1) + raw_dir + match.group(2), upstream
    )

    notes = Path(project["readme"]).read_text("utf8")

    return (
        notes.rstrip()
        + "\n\n---\n\nThe rest of this page is the upstream README.\n\n"
        + upstream.lstrip()
    )


def unpack(url: str, data: bytes) -> dict[str, tuple[bytes, int]]:
    """The archive's members, by name, with their permission bits."""
    members: dict[str, tuple[bytes, int]] = {}

    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                members[info.filename] = (zf.read(info), info.external_attr >> 16)
    elif url.endswith(".tar.gz"):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                source = tf.extractfile(member)
                assert source is not None
                members[member.name] = (source.read(), member.mode)
    else:
        raise ValueError("unsupported archive type: {}".format(url))

    return members


def package_files(
    package_name_with_version: str, cmd: str, members: dict[str, tuple[bytes, int]]
) -> dict[str, File]:
    """The released tree, as a wheel.

    An archive holds `clice/{bin/clice, lib/clang/<major>, ...}`, and clice
    reads its resource directory from `lib/clang/<major>` beside the directory
    holding its program. The wheel keeps that layout: the program goes to the
    environment's bin (`.data/scripts`), which clice's parent, the environment
    prefix, roots the resource directory at (`.data/data`).
    """
    data_path = Path(package_name_with_version + ".data")
    files: dict[str, File] = {}

    for name, (content, mode) in members.items():
        parts = PurePosixPath(name).parts
        if len(parts) < 3 or parts[0] != cmd:
            continue

        if parts[1] == "bin":
            files[data_path.joinpath("scripts", parts[-1]).as_posix()] = File(
                content=content, executable=True
            )
        elif parts[1] == "lib":
            files[
                data_path.joinpath("data", *parts[1:]).as_posix()
            ] = File(content=content, executable=bool(mode & 0o111))

    if not files:
        raise ValueError("no bin/ or lib/ files under {}/ in the archive".format(cmd))

    return files


def package_docs(package_name_with_version: str, config: Config) -> dict[str, File]:
    """The docs' Markdown sources of the release tag, without the built site.

    A GitHub source archive wraps the repository in `clice-<version>/`; the
    pages keep their own layout under the environment's share/doc/clice.
    """
    url = jinja2.Template(config.source_url).render(**config.context)
    print("downloading", url)

    members = unpack(url, download(url))
    data_path = Path(package_name_with_version + ".data")

    files: dict[str, File] = {}
    for name, (content, _mode) in members.items():
        parts = PurePosixPath(name).parts
        if len(parts) < 3 or parts[1] != "docs" or not name.endswith(".md"):
            continue

        destination = data_path.joinpath("data", "share", "doc", config.cmd, *parts[2:])
        files[destination.as_posix()] = File(content=content)

    if not files:
        raise ValueError("no docs/**/*.md files in the source archive")

    return files


def load_pyproject():
    p = tomllib.loads(
        Path(__file__, "..", "pyproject.toml").resolve().read_text("utf8")
    )

    return p


def generate_metadata(project: dict[str, Any], description: str):
    meta = copy.deepcopy(project)
    yield "Metadata-Version: 2.4"

    name = meta.pop("name")
    yield "Name: {}".format(name)

    version = meta.pop("version")
    yield "Version: {}".format(version)

    requires_version = meta.pop("requires-python")
    yield "Requires-Python: {}".format(requires_version)

    classifiers = meta.pop("classifiers", [])
    for classifier in classifiers:
        yield "Classifier: {}".format(classifier)

    summary = meta.pop("description", None)
    if summary:
        yield "Summary: {}".format(summary)

    license_field = meta.pop("license", None)
    if license_field:
        yield "License: {}".format(license_field)

    for license_file in meta.pop("license-files", []):
        yield "License-File: {}".format(license_file)

    keywords = meta.pop("keywords", None)
    if keywords:
        yield "Keywords: {}".format(",".join(keywords))

    for label, key in [("Author", "authors"), ("Maintainer", "maintainers")]:
        people: list[dict[str, str]] = cast(list[dict[str, str]], meta.pop(key, []))
        for person in people:
            author_name = person.get("name", "")
            author_email = person.get("email")
            if author_email:
                yield "{}: {}".format(
                    label,
                    Address(display_name=author_name, addr_spec=author_email),
                )
            else:
                yield "{}: {}".format(label, author_name)

    urls = meta.pop("urls", {})
    for url_name, url in urls.items():
        yield "Project-URL: {}, {}".format(url_name, url)

    readme = meta.pop("readme", None)
    if readme:
        yield "Description-Content-Type: text/markdown; charset=UTF-8; variant=GFM"
        yield ""
        yield description

    if meta:
        raise ValueError(
            "keys {} from pyproject.toml is not supported".format(list(meta.keys()))
        )


if __name__ == "__main__":
    main()
