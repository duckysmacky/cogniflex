package io.github.duckysmacky.cogniflex.processing.media;

import io.github.duckysmacky.cogniflex.analysis.ContentType;

public record ParsedMedia(
    ContentType mediaType,
    byte[] bytes,
    String filename,
    String contentType,
    long size,
    String extension,
    MediaFormat format,
    Dimensions dimensions
) { }
