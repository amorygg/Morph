/* Custom Lucide-style crisp SVG icons for every Morph tool */
(function () {
  "use strict";

  const BASE = 'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"';

  const ICON_PATHS = {
    // PDF Organize
    pdf_merge: '<path d="M8 6h12"/><path d="M8 12h12"/><path d="M8 18h12"/><path d="M3 6l3 3-3 3"/><path d="M3 12l3 3-3 3"/>',
    pdf_split: '<path d="M16 3h5v5"/><path d="M8 3H3v5"/><path d="M12 22v-8.3a4 4 0 0 0-1.172-2.872L3 3"/><path d="m15 9 6-6"/>',
    pdf_organize: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/>',
    pdf_remove_pages: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="15" x2="15" y2="15"/>',
    pdf_extract_pages: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M12 18v-6"/><path d="m9 15 3-3 3 3"/>',
    pdf_rotate: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
    pdf_normalize: '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8 7h8"/><path d="M8 17h8"/><path d="M12 7v10"/>',
    pdf_nup: '<rect x="3" y="4" width="18" height="16" rx="1.5"/><line x1="12" y1="4" x2="12" y2="20"/><line x1="3" y1="12" x2="21" y2="12"/>',
    pdf_scan: '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/><line x1="5" y1="12" x2="19" y2="12"/>',

    // PDF Compress / Edit
    pdf_compress: '<path d="M4 14h6v6"/><path d="M20 10h-6V4"/><path d="M14 10l7-7"/><path d="M3 21l7-7"/>',
    pdf_flatten: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
    pdf_grayscale: '<circle cx="12" cy="12" r="9"/><path d="M12 3v18"/><path d="M12 8l6-3"/><path d="M12 13l7-3.5"/><path d="M12 18l5-2.5"/>',
    pdf_repair: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    pdf_page_numbers: '<line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><line x1="10" y1="3" x2="8" y2="21"/><line x1="16" y1="3" x2="14" y2="21"/>',
    pdf_watermark: '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    pdf_crop: '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M18 22V8a2 2 0 0 0-2-2H2"/>',
    pdf_edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/>',
    pdf_forms: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9h10"/><path d="M7 13h6"/><polyline points="15 14 16.5 15.5 19 13"/>',
    pdf_ocr: '<circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/><line x1="8" y1="11" x2="14" y2="11"/><line x1="11" y1="8" x2="11" y2="14"/>',

    // PDF Convert
    images_to_pdf: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>',
    pdf_to_images: '<rect x="3" y="5" width="14" height="14" rx="2"/><path d="M17 9h2a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8a2 2 0 0 1-2-2v-2"/><circle cx="8" cy="10" r="1.3"/><path d="M3 16l4-4 3 3 2-2 5 5"/>',
    pdf_to_word: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M8 13l1.5 5L11 14l1.5 4L14 13"/>',
    pdf_to_pptx: '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
    pdf_to_excel: '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/><line x1="9" y1="3" x2="9" y2="21"/><line x1="15" y1="3" x2="15" y2="21"/>',
    pdf_to_markdown: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M6 15V9l3 3 3-3v6"/><path d="M16 9v6"/><path d="m14 13 2 2 2-2"/>',
    pdf_to_pdfa: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><polyline points="9 12 11 14 15 10"/>',
    html_to_pdf: '<circle cx="12" cy="12" r="9"/><line x1="2.5" y1="12" x2="21.5" y2="12"/><path d="M12 3a14 14 0 0 1 0 18"/><path d="M12 3a14 14 0 0 0 0 18"/>',

    // PDF Security
    pdf_protect: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    pdf_unlock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.6-1.7"/>',
    pdf_sign: '<path d="M3 17c2-3 4-5 6-5s1 4 3 4 3-3 5-3 2 2 4 2"/><line x1="3" y1="21" x2="21" y2="21"/><path d="M15 4l4 4"/>',
    pdf_redact: '<rect x="3" y="5" width="18" height="14" rx="2"/><rect x="6" y="9" width="12" height="3" fill="currentColor"/><line x1="6" y1="15" x2="14" y2="15"/>',
    pdf_compare: '<rect x="3" y="4" width="7" height="16" rx="1"/><rect x="14" y="4" width="7" height="16" rx="1"/><path d="M10 12h4"/>',
    pdf_metadata: '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><circle cx="7" cy="7" r="1"/>',
    extract_assets: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',

    // Office
    office_to_pdf: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/>',
    office_compress: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M12 11v6"/><path d="m9 14 3 3 3-3"/>',
    pptx_to_images: '<rect x="2" y="4" width="20" height="14" rx="2"/><circle cx="8" cy="10" r="1.5"/><path d="M21 15l-5-4-4 3-3-2-6 5"/>',
    images_to_pptx: '<rect x="2" y="4" width="20" height="14" rx="2"/><line x1="12" y1="8" x2="12" y2="14"/><line x1="9" y1="11" x2="15" y2="11"/>',
    slides_to_video: '<rect x="2" y="4" width="20" height="16" rx="2"/><polygon points="10 9 15 12 10 15 10 9"/>',
    office_extract_text: '<path d="M4 6h16"/><path d="M4 12h12"/><path d="M4 18h8"/><path d="M18 14v6"/><path d="m15 17 3 3 3-3"/>',
    document_convert: '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>',
    document_diff: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><line x1="9" y1="12" x2="15" y2="12"/><line x1="12" y1="9" x2="12" y2="15"/><line x1="9" y1="17" x2="15" y2="17"/>',

    // Images
    image_convert: '<polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/>',
    image_compress: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 9l6 6"/><path d="M15 9h-4v4"/>',
    image_resize: '<polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/>',
    favicon_pack: '<rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="4" y="15" width="6" height="6" rx="1"/>',
    remove_metadata: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="9" y1="9" x2="15" y2="15"/><line x1="15" y1="9" x2="9" y2="15"/>',
    remove_bg: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="12" cy="9" r="3"/><path d="M6 21c1-4 4-6 6-6s5 2 6 6"/>',
    upscale_image: '<rect x="3" y="11" width="10" height="10" rx="1.5"/><path d="M13 11l8-8"/><polyline points="15 3 21 3 21 9"/>',
    id_safe_watermark: '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8" cy="11" r="2"/><path d="M5.5 16c.6-1.5 1.7-2 2.5-2s1.9.5 2.5 2"/><line x1="13" y1="10" x2="19" y2="10"/><line x1="13" y1="14" x2="17" y2="14"/><line x1="4" y1="19" x2="20" y2="5"/>',
    image_watermark: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 17L17 7"/><path d="M13 16h4"/><circle cx="8.5" cy="8.5" r="1.3"/>',
    image_stitch: '<rect x="4" y="2" width="16" height="8" rx="1.5"/><rect x="4" y="14" width="16" height="8" rx="1.5"/><line x1="12" y1="10" x2="12" y2="14"/>',
    image_collage: '<rect x="3" y="3" width="8" height="8" rx="1.2"/><rect x="13" y="3" width="8" height="8" rx="1.2"/><rect x="3" y="13" width="8" height="8" rx="1.2"/><rect x="13" y="13" width="8" height="8" rx="1.2"/>',

    // Utilities
    data_convert: '<rect x="3" y="4" width="18" height="16" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="9" y1="4" x2="9" y2="20"/><path d="M14 14l2 2-2 2"/>',

    // Media
    mp4_to_mp3: '<rect x="2" y="5" width="10" height="14" rx="2"/><polygon points="6 10 9 12 6 14 6 10"/><path d="M16 17V7l6-2v10"/><circle cx="14.5" cy="17" r="2"/><circle cx="20.5" cy="15" r="2"/>',
    video_convert: '<rect x="2" y="4" width="20" height="16" rx="2"/><line x1="7" y1="4" x2="7" y2="20"/><line x1="17" y1="4" x2="17" y2="20"/><polygon points="10.5 9.5 14.5 12 10.5 14.5 10.5 9.5"/>',
    video_to_audio: '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>',
    video_to_gif: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M7 10h2v4H7z"/><path d="M12 10v4"/><path d="M15 10h3"/><path d="M15 12h2"/><path d="M15 10v4"/>',
    audio_convert: '<path d="M3 18v-6a9 9 0 0 1 18 0v6"/><path d="M21 19a2 2 0 0 1-2 2h-1a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2h3zM3 19a2 2 0 0 0 2 2h1a2 2 0 0 0 2-2v-3a2 2 0 0 0-2-2H3z"/>',
    video_compress: '<rect x="2" y="5" width="14" height="14" rx="2"/><polygon points="22 7 16 12 22 17 22 7"/><path d="M6 12h6"/>',
    audio_compress: '<line x1="4" y1="10" x2="4" y2="14"/><line x1="8" y1="7" x2="8" y2="17"/><line x1="12" y1="4" x2="12" y2="20"/><line x1="16" y1="8" x2="16" y2="16"/><line x1="20" y1="11" x2="20" y2="13"/>',
    media_trim_merge: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/>',
    video_resize_rotate: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M15 2l3 3-3 3"/>',
    video_subtitles: '<rect x="2" y="4" width="20" height="16" rx="2"/><line x1="6" y1="14" x2="12" y2="14"/><line x1="15" y1="14" x2="18" y2="14"/><line x1="6" y1="17" x2="18" y2="17"/>',
    audio_enhance: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/>',
    video_frames: '<rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/><line x1="3" y1="15" x2="21" y2="15"/><line x1="10" y1="3" x2="10" y2="21"/>',
    speech_to_text: '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/>',

    // Utilities
    zip_pack: '<path d="M21 8v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8"/><path d="M1 3h22v5H1z"/><line x1="10" y1="12" x2="14" y2="12"/>',
    zip_extract: '<path d="M21 8v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8"/><path d="M1 3h22v5H1z"/><path d="M12 17v-6"/><path d="m9 14 3-3 3 3"/>',
    batch_rename: '<path d="M4 7V4h16v3"/><path d="M9 20h6"/><path d="M12 4v16"/>',
    qr_maker: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3z"/><path d="M20 14v3h-1"/><path d="M14 20h7"/>',
    checksum: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>',
  };

  // Subtle semantic group accent tones (harmonized with #F0F6FD / #2B6CB0 palette)
  const GROUP_COLORS = {
    Convert:  { bg: "#EEF5FC", fg: "#2B6CB0" },
    Compress: { bg: "#ECF7F1", fg: "#1F7A4C" },
    Organize: { bg: "#F2F0FC", fg: "#5B4BC4" },
    Edit:     { bg: "#FEF6EC", fg: "#B45309" },
    Security: { bg: "#FDF1F1", fg: "#B3261E" },
    Office:   { bg: "#EDF5FA", fg: "#1D6F9A" },
    Media:    { bg: "#F4F1FA", fg: "#6D3FB8" },
    Utilities:{ bg: "#F0F4F8", fg: "#3B526B" },
  };

  window.MorphIcons = {
    svg(toolId, cls = "tool-svg") {
      const inner = ICON_PATHS[toolId] || '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>';
      return `<svg class="${cls}" ${BASE}>${inner}</svg>`;
    },
    badge(toolId, group, size = "md") {
      const tone = GROUP_COLORS[group] || GROUP_COLORS.Utilities;
      return `<span class="tool-icon-badge tool-icon-${size}" style="background:${tone.bg};color:${tone.fg};">${this.svg(toolId, "tool-svg")}</span>`;
    },
  };
})();
