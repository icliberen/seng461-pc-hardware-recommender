(function () {
  "use strict";

  function escapeHtml(text) {
    return String(text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeUrl(rawUrl) {
    const trimmed = String(rawUrl || "").trim();
    if (/^https?:\/\//i.test(trimmed)) {
      return trimmed;
    }
    return "";
  }

  function formatInline(escapedText) {
    const placeholders = [];
    function stash(html) {
      const token = "\u0000" + placeholders.length + "\u0000";
      placeholders.push(html);
      return token;
    }

    let out = escapedText.replace(/`([^`]+)`/g, function (_m, code) {
      return stash("<code>" + code + "</code>");
    });
    out = out.replace(
      /\[([^\]]+)\]\(([^()\s]+(?:\([^()\s]*\)[^()\s]*)*)\)/g,
      function (_m, label, url) {
        const safe = sanitizeUrl(url);
        if (!safe) {
          return label;
        }
        return stash(
          '<a href="' +
            safe +
            '" target="_blank" rel="noopener noreferrer">' +
            label +
            "</a>"
        );
      }
    );
    out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/\*([^\s*](?:[^*]*[^\s*])?)\*/g, "<em>$1</em>");
    out = out.replace(/\u0000(\d+)\u0000/g, function (_m, idx) {
      return placeholders[Number(idx)];
    });
    return out;
  }

  function renderSafeMarkdown(markdown) {
    const escaped = escapeHtml(markdown).replace(/\r\n/g, "\n");
    const lines = escaped.split("\n");
    const html = [];
    let inUl = false;
    let inOl = false;
    let inCode = false;
    let codeLines = [];

    function closeLists() {
      if (inUl) {
        html.push("</ul>");
        inUl = false;
      }
      if (inOl) {
        html.push("</ol>");
        inOl = false;
      }
    }

    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];

      if (line.trim().startsWith("```")) {
        closeLists();
        if (inCode) {
          html.push("<pre><code>" + codeLines.join("\n") + "</code></pre>");
          codeLines = [];
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }

      if (inCode) {
        codeLines.push(line);
        continue;
      }

      const trimmed = line.trim();
      if (!trimmed) {
        closeLists();
        continue;
      }

      if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
        closeLists();
        html.push("<hr>");
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,6})\s+(.*)$/);
      if (headingMatch) {
        closeLists();
        const level = Math.min(6, headingMatch[1].length + 1);
        html.push("<h" + level + ">" + formatInline(headingMatch[2]) + "</h" + level + ">");
        continue;
      }

      const ulMatch = trimmed.match(/^[-*]\s+(.*)$/);
      if (ulMatch) {
        if (inOl) {
          html.push("</ol>");
          inOl = false;
        }
        if (!inUl) {
          html.push("<ul>");
          inUl = true;
        }
        html.push("<li>" + formatInline(ulMatch[1]) + "</li>");
        continue;
      }

      const olMatch = trimmed.match(/^\d+\.\s+(.*)$/);
      if (olMatch) {
        if (inUl) {
          html.push("</ul>");
          inUl = false;
        }
        if (!inOl) {
          html.push("<ol>");
          inOl = true;
        }
        html.push("<li>" + formatInline(olMatch[1]) + "</li>");
        continue;
      }

      closeLists();
      html.push("<p>" + formatInline(trimmed) + "</p>");
    }

    if (inCode) {
      html.push("<pre><code>" + codeLines.join("\n") + "</code></pre>");
    }
    closeLists();
    return html.join("");
  }

  window.renderSafeMarkdown = renderSafeMarkdown;
})();
