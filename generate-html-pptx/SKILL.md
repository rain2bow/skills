---
name: generate-html-pptx
description: Create HTML presentations that are optimized for conversion to PPTX via dom-to-pptx. Use when the user wants to create a PowerPoint presentation from HTML. This skill generates visually stunning slides using dom-to-pptx-compatible CSS (no animations, fixed dimensions, inline styles).
---

# Generate HTML for PPTX

Create HTML presentations optimized for dom-to-pptx conversion. Unlike frontend-slides which targets browser viewing, this skill generates HTML that dom-to-pptx can accurately convert to editable PowerPoint slides.

## Core Differences from frontend-slides

| frontend-slides | generate-html-pptx |
|-----------------|-------------------|
| 100vh viewport fitting | Fixed 1920x1080 dimensions |
| CSS clamp() responsive | Fixed pixel sizes |
| CSS animations/transitions | Static layout (animations not captured) |
| Scroll-snap navigation | Export as separate PPTX slides |
| Complex hover effects | Static composition |

## dom-to-pptx Compatibility Rules (CRITICAL)

dom-to-pptx reads computed styles and positions. Follow these rules strictly:

### Dimensions
```
✅ Fixed size containers: width: 1920px; height: 1080px;
❌ No vh/vw/vmin/vmax units on slides
❌ No responsive clamp() sizing
```

### Positioning
```
✅ position: relative (containers) + position: absolute (children)
✅ display: flex with justify-content/align-items
✅ display: grid
❌ transform: translate() or scale()
❌ transform: rotate() only supported (not other transforms)
```

### Styling
```
✅ inline styles on every element
✅ background: linear-gradient() - works perfectly
❌ CSS animations/transitions (not captured)
❌ backdrop-filter: blur()
❌ radial-gradient (limited support)
❌ text-shadow (limited)
❌ CSS variables as colors (may fail)
```

### Images
```
✅ Full HTTPS URLs: https://images.unsplash.com/photo-xxx
✅ data:image/png;base64,... (inline base64)
❌ Relative paths: ./images/photo.jpg
❌ Local file:// URLs
```

### Fonts
```
✅ Google Fonts with crossorigin="anonymous"
<link href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;700&display=swap" rel="stylesheet" crossorigin="anonymous">
❌ Fonts without CORS support
```

---

## Phase 1: Content Discovery

Ask all questions in a single call:

**Question 1 — Purpose** (header: "Purpose"):
What is this presentation for? Options: Pitch deck / Teaching-Tutorial / Conference talk / Business report / General

**Question 2 — Slide Count** (header: "Slides"):
How many slides do you need? Options: 3-5 / 6-10 / 10-20 / 20+

**Question 3 — Content** (header: "Content"):
Do you have content ready? Options: All content ready / Rough notes / Topic only

**Question 4 — Style Direction** (header: "Style"):
What visual style? Options:
- "Show me options" — Generate 3 style previews
- "I know what I want" — Pick from preset list directly

### If Content Ready
Ask user to share the content (slide titles, bullet points, key messages).

### If Rough Notes or Topic Only
Ask them to describe the topic and key points they want to cover.

---

## Phase 2: Style Selection

### If "Show me options"
Read [STYLE_PRESETS.md](STYLE_PRESETS.md) for available styles and their dom-to-pptx-compatible specifications.

Generate 3 single-slide HTML previews using the chosen aesthetic. Each preview should be self-contained, showing a title slide at 1920x1080 with inline styles.

Save to `.claude-design/slide-previews/` (style-a.html, style-b.html, style-c.html).

Open each preview automatically.

### If "I know what I want"
Show the preset list and let them pick directly.

---

## Phase 3: Generate Presentation

Read [STYLE_PRESETS.md](STYLE_PRESETS.md) and [TEMPLATE.md](TEMPLATE.md) for the chosen style's CSS values and HTML structure.

### HTML Generation Rules

1. **Each slide = one .slide div with fixed 1920x1080 dimensions**
```html
<div class="slide" style="width: 1920px; height: 1080px; position: relative; overflow: hidden; background: #1a1a1a;">
```

2. **ALL styles inline — no <style> blocks for slide content**
```html
<h1 style="font-size: 72px; color: #ffffff; font-family: Arial, sans-serif; margin: 0;">Title</h1>
```

3. **Use absolute positioning for precise layout**
```html
<div class="slide" style="width: 1920px; height: 1080px; position: relative;">
  <div style="position: absolute; left: 100px; top: 200px; width: 800px;">
    <h1 style="...">Heading</h1>
  </div>
  <div style="position: absolute; right: 100px; top: 300px; width: 500px;">
    <img src="https://..." style="width: 500px; height: 300px; object-fit: cover;" />
  </div>
</div>
```

4. **Text hierarchy with clear size contrast**
- Title: 60-72px
- H2: 40-48px
- Body: 24-32px
- Caption: 18-20px

5. **Images use full HTTPS URLs**
```html
<img src="https://images.unsplash.com/photo-xxx?w=800" style="width: 400px; height: 300px; object-fit: cover; border-radius: 12px;" />
```

6. **Gradients via inline linear-gradient**
```html
<div style="background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);">
```

7. **Google Fonts link with crossorigin**
```html
<link href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;700&display=swap" rel="stylesheet" crossorigin="anonymous">
```

8. **No CSS animations, transitions, or hover effects**

9. **Lists use ul/li with inline styles**
```html
<ul style="list-style: disc; padding-left: 40px; margin: 0;">
  <li style="font-size: 28px; color: #333; margin-bottom: 16px;">Point 1</li>
  <li style="font-size: 28px; color: #333; margin-bottom: 16px;">Point 2</li>
</ul>
```

10. **Shadow via box-shadow inline**
```html
<div style="box-shadow: 0 10px 40px rgba(0,0,0,0.3); border-radius: 16px;">
```

### Slide Content Guidelines

| Slide Type | Content |
|------------|---------|
| Title slide | Logo/brand, main title, subtitle, optional tagline |
| Section divider | Section number, section title |
| Content slide | Heading + 4-6 bullets OR heading + paragraphs |
| Two-column | Heading + split content (text/image) |
| Image slide | Full-width image with optional caption |
| Quote slide | Large quote text + attribution |
| Stats/numbers | Large numbers with labels |

### Output Structure

Generate a single HTML file with multiple `.slide` divs, plus a separate JavaScript snippet for dom-to-pptx export.

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Presentation Title</title>
  <link href="https://fonts.googleapis.com/css2?family=..." rel="stylesheet" crossorigin="anonymous">
</head>
<body>
  <!-- Slide 1 -->
  <div class="slide" style="width: 1920px; height: 1080px; position: relative; overflow: hidden; background: linear-gradient(135deg, #1a1a1a 0%, #2d2d2d 100%);">
    <div style="position: absolute; left: 120px; top: 400px;">
      <h1 style="font-size: 72px; color: #ffffff; margin: 0;">Presentation Title</h1>
      <p style="font-size: 32px; color: #cccccc; margin-top: 24px;">Subtitle goes here</p>
    </div>
  </div>

  <!-- Slide 2 -->
  <div class="slide" style="width: 1920px; height: 1080px; position: relative; overflow: hidden; background: #ffffff;">
    <!-- ... content ... -->
  </div>

  <!-- More slides... -->
</body>
</html>
```

---

## Phase 4: Export to PPTX

After generating the HTML, provide the user with:

1. **The HTML file location**

2. **The export code snippet** to add to the HTML:
```html
<script src="https://cdn.jsdelivr.net/npm/dom-to-pptx@latest/dist/dom-to-pptx.bundle.js"></script>
<script>
  document.getElementById('exportBtn').addEventListener('click', async () => {
    const slides = document.querySelectorAll('.slide');
    await domToPptx.exportToPptx(Array.from(slides), {
      fileName: 'presentation.pptx',
    });
  });
</script>
<button id="exportBtn" style="position: fixed; top: 20px; right: 20px; padding: 12px 24px; background: #4361ee; color: white; border: none; border-radius: 8px; cursor: pointer; font-size: 16px;">Export PPTX</button>
```

3. **Instructions**:
   - Open the HTML in a browser
   - Click "Export PPTX" button
   - Wait for download

---

## Phase 5: Delivery

1. Confirm all slides are present and properly laid out
2. Point out any manual adjustments that might be needed in PowerPoint after export
3. Note any images that may need CORS-accessible URLs

---

## Supporting Files

| File | Purpose |
|------|---------|
| [STYLE_PRESETS.md](STYLE_PRESETS.md) | dom-to-pptx-compatible visual presets with CSS values |
| [TEMPLATE.md](TEMPLATE.md) | HTML structure and code patterns |
