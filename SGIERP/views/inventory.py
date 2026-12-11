"""SGIERP Inventory views."""
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse
from django.contrib import messages
from django.db import models, transaction
from django.db.models import Sum, Q, Prefetch, F
from django.db.models.functions import Coalesce
from decimal import Decimal, InvalidOperation
from django.core.paginator import Paginator
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from PIL import Image
import io
import json
import re
from datetime import datetime, time as dt_time

from SGIERP.decorators import sgi_login_required, sgi_admin_required, sgi_delete_passcode_required, get_sgi_user
from SGIERP.models import Item, Machine, Process, ItemProcess, Assignee, StockHistory, ERPConfig
from SGIERP.services import add_initial_stock, move_stock, get_completed_process, get_rejected_process


def _pdf_wrap(text, font_name, font_size, max_width, max_lines=3):
    """Wrap text to fit max_width, with character-level fallback for long words with no spaces."""
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase.pdfmetrics import stringWidth
    lines = []
    remaining = str(text).strip()
    while remaining and len(lines) < max_lines:
        word_lines = simpleSplit(remaining, font_name, font_size, max_width)
        if not word_lines:
            break
        candidate = word_lines[0]
        if stringWidth(candidate, font_name, font_size) <= max_width:
            lines.append(candidate)
            remaining = remaining[len(candidate):].lstrip()
        else:
            # Character-level break — fit as many chars as possible
            buf = ''
            for ch in remaining:
                if stringWidth(buf + ch, font_name, font_size) <= max_width:
                    buf += ch
                else:
                    break
            if not buf:
                buf = remaining[0]  # at minimum take 1 char
            lines.append(buf)
            remaining = remaining[len(buf):]
    return lines or [str(text)[:30]]


@sgi_login_required
@require_POST
def table_pdf_export(request):
    """Render the rows currently shown in a page table as a downloadable PDF."""
    try:
        payload = json.loads(request.body or b'{}')
        if not isinstance(payload, dict):
            raise ValueError('Invalid table data.')
        headers = payload.get('headers', [])
        rows = payload.get('rows', [])
        title = str(payload.get('title') or 'Table Export')[:120]
        filename = re.sub(r'[^A-Za-z0-9_-]+', '_', str(payload.get('filename') or 'export'))[:80] or 'export'
        planning_layout = payload.get('layout') == 'planning'
        if not isinstance(headers, list) or not headers or len(headers) > 30:
            raise ValueError('The table has an unsupported number of columns.')
        if not isinstance(rows, list) or len(rows) > 3000:
            raise ValueError('The table has too many rows to export.')
        clean_rows = []
        for row in rows:
            if not isinstance(row, list) or len(row) != len(headers):
                continue
            clean_row = []
            for value in row:
                if isinstance(value, dict) and isinstance(value.get('image'), str) and value['image'].startswith('data:image/'):
                    clean_row.append({'text': str(value.get('text') or '')[:2000], 'image': value['image'][:700000]})
                else:
                    clean_row.append(str(value or '')[:2000])
            clean_rows.append(clean_row)
    except (json.JSONDecodeError, ValueError, TypeError) as error:
        return JsonResponse({'error': str(error) or 'Invalid table data.'}, status=400)

    from io import BytesIO
    from xml.sax.saxutils import escape
    import base64
    from reportlab.platypus import Image as PdfImage
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfgen import canvas
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle

    image_rows = any(isinstance(value, dict) and value.get('image') for row in clean_rows for value in row)
    if image_rows or planning_layout:
        response = HttpResponse(content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
        pdf = canvas.Canvas(response, pagesize=A4, pageCompression=1)
        page_width, page_height = A4
        margin = 24
        header_bottom = page_height - 55
        columns = 2 if planning_layout else 4
        rows_per_page = 10 if planning_layout else 5
        items_per_page = columns * rows_per_page
        cell_width = (page_width - 2 * margin) / columns
        cell_height = (header_bottom - 22) / rows_per_page
        skip_headers = {'created by', 'active', 'inactive', 'status', 'created', 'created date', 'date created'}

        page_count = max(1, (len(clean_rows) + items_per_page - 1) // items_per_page)
        for page_index in range(page_count):
            page_rows = clean_rows[page_index * items_per_page:(page_index + 1) * items_per_page]
            pdf.setFillColorRGB(.09, .16, .28)
            pdf.setFont('Helvetica-Bold', 15)
            pdf.drawString(margin, page_height - 29, title[:44])
            pdf.setFillColorRGB(.36, .41, .48)
            pdf.setFont('Helvetica', 8.5)
            pdf.drawRightString(page_width - margin, page_height - 28, f'A4 | {items_per_page} items per page')

            for index, row in enumerate(page_rows):
                grid_row, column = divmod(index, columns)
                x = margin + column * cell_width
                y = header_bottom - (grid_row + 1) * cell_height
                pdf.setStrokeColorRGB(.82, .85, .88)
                pdf.setLineWidth(.55)
                pdf.roundRect(x + 2, y + 2, cell_width - 4, cell_height - 4, 3, stroke=1, fill=0)
                image_value = next((value for value in row if isinstance(value, dict) and value.get('image')), None)
                if planning_layout:
                    image_box = 44
                    image_x = x + 9
                    image_y = y + (cell_height - image_box) / 2
                    image_drawn = False
                    if image_value:
                        try:
                            image_data = base64.b64decode(image_value['image'].split(',', 1)[1], validate=True)
                            image = ImageReader(BytesIO(image_data))
                            image_w, image_h = image.getSize()
                            scale = min(image_box / image_w, image_box / image_h)
                            draw_w, draw_h = image_w * scale, image_h * scale
                            pdf.drawImage(image, image_x + (image_box - draw_w) / 2, image_y + (image_box - draw_h) / 2,
                                          width=draw_w, height=draw_h, preserveAspectRatio=True, mask='auto')
                            image_drawn = True
                        except (ValueError, IndexError, TypeError):
                            pass
                    if not image_drawn:
                        pdf.setFillColorRGB(.94, .96, .98)
                        pdf.roundRect(image_x, image_y, image_box, image_box, 3, stroke=0, fill=1)
                        pdf.setFillColorRGB(.48, .53, .60)
                        pdf.setFont('Helvetica', 7.2)
                        pdf.drawCentredString(image_x + image_box / 2, image_y + image_box / 2 - 3, 'No image')

                    text_values = [(str(headers[position]), str(value.get('text') or '') if isinstance(value, dict) else str(value or ''))
                                   for position, value in enumerate(row)]
                    item_value = next((value for header, value in text_values if header.strip().lower() in {'item', 'product', 'name', 'item name'}), '')
                    card_text_x = image_x + image_box + 10
                    card_text_width = cell_width - (card_text_x - x) - 9
                    item_lines = _pdf_wrap(item_value.replace('\n', ' ').encode('latin-1', 'replace').decode('latin-1'),
                                           'Helvetica-Bold', 11.2, card_text_width, 2)
                    pdf.setFillColorRGB(.09, .16, .28)
                    pdf.setFont('Helvetica-Bold', 11.2)
                    text_y = y + cell_height - 12
                    for line_number, line in enumerate(item_lines):
                        pdf.drawString(card_text_x, text_y - line_number * 12, line)

                    visible_details = [(header, value) for header, value in text_values
                                       if header.strip().lower() not in {
                                           '#', 'image', 'item', 'product', 'name', 'item name',
                                           'completed', 'completed coverage',
                                       } and value.strip()]
                    detail_priority = {
                        'quantity': 0, 'qty': 0, 'qty / machine': 0,
                        'date': 1, 'date & time': 1,
                        'from': 2, 'to': 3, 'type': 4,
                    }
                    visible_details.sort(key=lambda detail: detail_priority.get(detail[0].strip().lower(), 5))
                    detail_y = text_y - len(item_lines) * 12 - 2
                    detail_line_height = 9.5
                    pdf.setFillColorRGB(.30, .35, .42)
                    pdf.setFont('Helvetica', 8.5)
                    for header, value in visible_details[:4]:
                        short_header = {
                            'qty / machine': 'Qty / Machine',
                            'completed stock available': 'Stock Available',
                            'units possible': 'Units Possible',
                        }.get(header.strip().lower(), header)
                        detail = f'{short_header}: {value.replace(chr(10), " ")}'.encode('latin-1', 'replace').decode('latin-1')
                        lines = simpleSplit(detail, 'Helvetica', 8.5, card_text_width)
                        for line in lines[:2]:
                            if detail_y < y + 7:
                                break
                            pdf.drawString(card_text_x, detail_y, line)
                            detail_y -= detail_line_height
                    continue

                image_box_h = 38 if planning_layout else 72
                image_box_w = min(cell_width - 20, 72) if planning_layout else cell_width - 14
                image_y = y + cell_height - image_box_h - (10 if planning_layout else 8)
                image_drawn = False
                if image_value:
                    try:
                        image_data = base64.b64decode(image_value['image'].split(',', 1)[1], validate=True)
                        image = ImageReader(BytesIO(image_data))
                        image_w, image_h = image.getSize()
                        scale = min(image_box_w / image_w, image_box_h / image_h)
                        draw_w, draw_h = image_w * scale, image_h * scale
                        pdf.drawImage(image, x + (cell_width - draw_w) / 2, image_y + (image_box_h - draw_h) / 2,
                                      width=draw_w, height=draw_h, preserveAspectRatio=True, mask='auto')
                        image_drawn = True
                    except (ValueError, IndexError, TypeError):
                        pass
                if not image_drawn:
                    pdf.setFillColorRGB(.94, .96, .98)
                    pdf.roundRect(x + 10, image_y, image_box_w, image_box_h, 3, stroke=0, fill=1)
                    pdf.setFillColorRGB(.48, .53, .60)
                    pdf.setFont('Helvetica', 8)
                    pdf.drawCentredString(x + cell_width / 2, image_y + image_box_h / 2 - 3, 'No image')

                text_values = [(str(headers[position]), str(value.get('text') or '') if isinstance(value, dict) else str(value or ''))
                               for position, value in enumerate(row)
                               if not isinstance(value, dict) or not value.get('image')]
                code_index = next((position for position, (header, value) in enumerate(text_values)
                                   if header.strip().lower() in {'code', 'item code', 'product code'} and value.strip()), None)
                title_index = next((position for position, (header, value) in enumerate(text_values)
                                    if header.strip().lower() in {'item', 'product', 'name', 'item name'} and position != code_index and value.strip()), None)
                if title_index is None and code_index is not None:
                    title_index = code_index
                    code_index = None

                code_text = text_values[code_index][1] if code_index is not None else ''
                code_font = 9.8 if planning_layout else 9.5
                code_leading = 11 if planning_layout else 10
                text_top = image_y - (7 if planning_layout else 9)
                code_lines = _pdf_wrap(code_text.replace('\n', ' ').encode('latin-1', 'replace').decode('latin-1'), 'Helvetica-Bold', code_font, cell_width - 14, 2) if code_text else []
                pdf.setFillColorRGB(.09, .16, .28)
                pdf.setFont('Helvetica-Bold', code_font)
                for line_number, line in enumerate(code_lines):
                    pdf.drawCentredString(x + cell_width / 2, text_top - line_number * code_leading, line)

                title_text = text_values[title_index][1] if title_index is not None else ''
                name_y_start = text_top - len(code_lines) * code_leading - (3 if planning_layout else 2)
                title_font = 8.5 if planning_layout else 7.5
                title_leading = 9.5 if planning_layout else 8.5
                title_lines = _pdf_wrap(title_text.replace('\n', ' ').encode('latin-1', 'replace').decode('latin-1'), 'Helvetica', title_font, cell_width - 14, 3 if planning_layout else 2)
                pdf.setFont('Helvetica', title_font)
                for line_number, line in enumerate(title_lines):
                    pdf.drawCentredString(x + cell_width / 2, name_y_start - line_number * title_leading, line)

                detail_y = name_y_start - len(title_lines) * title_leading - (5 if planning_layout else 4)
                detail_font = 7.2 if planning_layout else 6.2
                detail_leading = 8 if planning_layout else 7.2
                pdf.setFillColorRGB(.30, .35, .42)
                pdf.setFont('Helvetica', detail_font)
                visible_details = [(header, value) for position, (header, value) in enumerate(text_values)
                                   if position != title_index and position != code_index and header.strip() and header.strip().lower() not in skip_headers and value.strip()]
                for detail_index, (header, value) in enumerate(visible_details[:6 if planning_layout else 4]):
                    detail = f'{header[:13]}: {value.replace(chr(10), " ")}'.encode('latin-1', 'replace').decode('latin-1')
                    lines = simpleSplit(detail, 'Helvetica', detail_font, cell_width - 14)
                    pdf.drawCentredString(x + cell_width / 2, detail_y - detail_index * detail_leading,
                                          lines[0][:54] if lines else '')

            pdf.setFillColorRGB(.40, .44, .50)
            pdf.setFont('Helvetica', 8)
            pdf.drawCentredString(page_width / 2, 10, f'Page {page_index + 1} of {page_count}  |  {len(clean_rows)} items')
            pdf.showPage()
        pdf.save()
        return response

    page_size = landscape(A4) if len(headers) > 6 else A4
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=page_size, rightMargin=14 * mm, leftMargin=14 * mm,
                            topMargin=17 * mm, bottomMargin=15 * mm, title=title)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('ExportTitle', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=15, leading=18, alignment=0, spaceAfter=4)
    header_style = ParagraphStyle('ExportHeader', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=7.6, leading=9, textColor=colors.white)
    cell_style = ParagraphStyle('ExportCell', parent=styles['Normal'], fontName='Helvetica', fontSize=7.4, leading=9, wordWrap='CJK')
    data = [[Paragraph(escape(str(value or '')) or '&nbsp;', header_style) for value in headers]]
    for row in clean_rows:
        pdf_row = []
        for value in row:
            if isinstance(value, dict) and value.get('image'):
                try:
                    image_data = base64.b64decode(value['image'].split(',', 1)[1], validate=True)
                    image = PdfImage(BytesIO(image_data), width=34, height=34)
                    image.hAlign = 'LEFT'
                    label = escape(str(value.get('text') or ''))
                    pdf_row.append([image, Paragraph(label.replace('\n', '<br/>'), cell_style)] if label else image)
                    continue
                except (ValueError, IndexError, TypeError):
                    value = value.get('text', '')
            pdf_row.append(Paragraph(escape(str(value or '')).replace('\n', '<br/>') or '&nbsp;', cell_style))
        data.append(pdf_row)
    col_width = doc.width / len(headers)
    table = LongTable(data, colWidths=[col_width] * len(headers), repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#18304F')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('GRID', (0, 0), (-1, -1), .35, colors.HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F5F8FC')]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    doc.build([Paragraph(escape(title), title_style), table])
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
    return response


def _get_default_per_page(request):
    """Return the app-configured default rows per page."""
    try:
        user = get_sgi_user(request)
        return user.erp_profile.default_per_page if user and hasattr(user, 'erp_profile') else '20'
    except Exception:
        return '20'


def compress_image(image_file, max_size_kb=500, quality=85):
    """Compress image to reduce file size while maintaining quality."""
    img = Image.open(image_file)

    # Convert to RGB if necessary (for PNG with transparency)
    if img.mode in ('RGBA', 'LA', 'P'):
        img = img.convert('RGB')

    # Create a BytesIO object to save the compressed image
    output = io.BytesIO()

    # Save with compression
    img.save(output, format='JPEG', quality=quality, optimize=True)

    # Check if file size is still too large and reduce quality if needed
    output.seek(0)
    while output.tell() > max_size_kb * 1024 and quality > 10:
        quality -= 5
        output = io.BytesIO()
        img.save(output, format='JPEG', quality=quality, optimize=True)
        output.seek(0)

    output.seek(0)
    return output


@sgi_login_required
def item_catalog(request):
    """Item Catalog page — manage item definitions (code, name, unit, category)."""
    search = request.GET.get('q', '').strip()
    category_filter = request.GET.get('category', '')
    status_filter = request.GET.get('status', 'active')
    per_page = request.GET.get('per_page', _get_default_per_page(request))

    items_qs = Item.objects.all()

    if search:
        items_qs = items_qs.filter(
            Q(code__icontains=search) | Q(name__icontains=search)
        )
    if category_filter:
        items_qs = items_qs.filter(category__icontains=category_filter)
    if status_filter == 'inactive':
        items_qs = items_qs.filter(is_active=False)
    elif status_filter:
        items_qs = items_qs.filter(is_active=True)

    items_qs = items_qs.order_by('code')

    # Pagination
    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if per_page == 'all':
        items = items_qs.all()
        page_obj = None
        start_index = 1
        end_index = items.count()
        total_count = items.count()
    else:
        per_page_int = int(per_page)
        paginator = Paginator(items_qs, per_page_int)
        page_number = request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        items = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1
        end_index = min(page_obj.number * per_page_int, paginator.count)
        total_count = paginator.count

    # Get unique categories for filter - optimize
    categories = Item.objects.filter(is_active=True).values_list('category', flat=True).distinct()
    categories = sorted([c for c in categories if c])

    context = {
        'items': items,
        'categories': categories,
        'search': search,
        'category_filter': category_filter,
        'status_filter': status_filter,
        'page_title': 'Item Catalog',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    }
    return render(request, 'sgierp/inventory/catalog.html', context)


@sgi_login_required
def item_catalog_pdf(request):
    """Download the filtered item catalog as an A4 PDF (20 cards per page)."""
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader, simpleSplit
    from reportlab.pdfgen import canvas

    search = request.GET.get('q', '').strip()
    category_filter = request.GET.get('category', '').strip()
    status_filter = request.GET.get('status', 'active')
    items_qs = Item.objects.select_related('created_by').all()
    if search:
        items_qs = items_qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
    if category_filter:
        items_qs = items_qs.filter(category__icontains=category_filter)
    if status_filter == 'inactive':
        items_qs = items_qs.filter(is_active=False)
    elif status_filter:
        items_qs = items_qs.filter(is_active=True)
    items = list(items_qs.order_by('code'))

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="sgi_item_catalog.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4, pageCompression=1)
    page_width, page_height = A4
    margin = 24
    header_bottom = page_height - 55
    grid_width = page_width - 2 * margin
    grid_height = header_bottom - 22
    cell_width = grid_width / 4
    cell_height = grid_height / 5

    def printable(value, limit=None):
        text = str(value or '').encode('latin-1', 'replace').decode('latin-1')
        if limit and len(text) > limit:
            text = text[:max(0, limit - 3)].rstrip() + '...'
        return text

    page_count = max(1, (len(items) + 19) // 20)
    for page_index in range(page_count):
        page_items = items[page_index * 20:(page_index + 1) * 20]
        pdf.setFillColorRGB(.09, .16, .28)
        pdf.setFont('Helvetica-Bold', 15)
        pdf.drawString(margin, page_height - 29, 'SGI Item Catalog')
        pdf.setFillColorRGB(.36, .41, .48)
        pdf.setFont('Helvetica', 8.5)
        pdf.drawRightString(page_width - margin, page_height - 28, 'A4 | 20 items per page')
        subtitle_parts = []
        if search:
            subtitle_parts.append(f'Search: {printable(search, 40)}')
        if category_filter:
            subtitle_parts.append(f'Category: {printable(category_filter, 28)}')
        if status_filter:
            subtitle_parts.append(f'Status: {"Inactive" if status_filter == "inactive" else "Active"}')
        pdf.drawString(margin, page_height - 43, '  |  '.join(subtitle_parts) or 'Complete item catalog')

        for index, item in enumerate(page_items):
            row, column = divmod(index, 4)
            x = margin + column * cell_width
            y = header_bottom - (row + 1) * cell_height
            pdf.setStrokeColorRGB(.82, .85, .88)
            pdf.setLineWidth(.55)
            pdf.roundRect(x + 2, y + 2, cell_width - 4, cell_height - 4, 3, stroke=1, fill=0)

            image_box_w = cell_width - 14
            image_box_h = 72
            image_y = y + cell_height - 80
            image_drawn = False
            if item.image:
                try:
                    with item.image.open('rb') as image_file:
                        image_data = BytesIO(image_file.read())
                    image = ImageReader(image_data)
                    image_w, image_h = image.getSize()
                    scale = min(image_box_w / image_w, image_box_h / image_h)
                    draw_w, draw_h = image_w * scale, image_h * scale
                    pdf.drawImage(image, x + (cell_width - draw_w) / 2, image_y + (image_box_h - draw_h) / 2,
                                  width=draw_w, height=draw_h, preserveAspectRatio=True, mask='auto')
                    image_drawn = True
                except Exception:
                    image_drawn = False
            if not image_drawn:
                pdf.setFillColorRGB(.94, .96, .98)
                pdf.roundRect(x + 10, image_y, image_box_w, image_box_h, 3, stroke=0, fill=1)
                pdf.setFillColorRGB(.48, .53, .60)
                pdf.setFont('Helvetica', 8)
                pdf.drawCentredString(x + cell_width / 2, image_y + image_box_h / 2 - 3, 'No image')

            pdf.setFillColorRGB(.09, .16, .28)
            pdf.setFont('Helvetica-Bold', 9.5)
            code_lines = _pdf_wrap(printable(item.code), 'Helvetica-Bold', 9.5, cell_width - 14, 2)
            for line_number, line in enumerate(code_lines):
                pdf.drawCentredString(x + cell_width / 2, y + cell_height - 89 - line_number * 10, line)

            name_y_start = y + cell_height - 89 - len(code_lines) * 10 - 2
            name_lines = _pdf_wrap(printable(item.name), 'Helvetica', 7.5, cell_width - 14, 3)
            pdf.setFont('Helvetica', 7.5)
            for line_number, line in enumerate(name_lines):
                pdf.drawCentredString(x + cell_width / 2, name_y_start - line_number * 8.5, line)

            pdf.setFillColorRGB(.30, .35, .42)
            pdf.setFont('Helvetica', 6.2)
            details = [
                f'Unit: {printable(item.get_unit_display(), 14)}  |  Min: {printable(item.min_stock_level if item.min_stock_level is not None else "-", 12)}',
            ]
            detail_y_start = name_y_start - len(name_lines) * 8.5 - 4
            for line_number, detail in enumerate(details):
                pdf.drawCentredString(x + cell_width / 2, detail_y_start - line_number * 7.2, detail)
        pdf.setFillColorRGB(.40, .44, .50)
        pdf.setFont('Helvetica', 8)
        pdf.drawCentredString(page_width / 2, 10, f'Page {page_index + 1} of {page_count}  |  {len(items)} items')
        pdf.showPage()
    pdf.save()
    return response


@sgi_login_required
def inventory_pdf(request):
    """Download the filtered inventory stock entries as an A4 PDF (20 cards per page, layout same as item catalog)."""
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    search = request.GET.get('q', '').strip()
    process_filter = request.GET.get('process', '').strip()
    status_filter = request.GET.get('status', 'active')
    process_status = request.GET.get('process_status', 'non_completed')

    entries_qs = ItemProcess.objects.filter(quantity__gt=0).exclude(
        process__is_rejected_process=True
    ).select_related(
        'item', 'process', 'assigned_to'
    )

    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )
    if process_filter:
        try:
            entries_qs = entries_qs.filter(process_id=int(process_filter))
        except (ValueError, TypeError):
            pass
    if status_filter == 'inactive':
        entries_qs = entries_qs.filter(item__is_active=False)
    elif status_filter:
        entries_qs = entries_qs.filter(item__is_active=True)

    completed = get_completed_process()
    if process_status == 'completed':
        entries_qs = entries_qs.filter(process=completed) if completed else entries_qs.none()
    elif process_status == 'rejected':
        entries_qs = entries_qs.none()
    elif process_status == 'non_completed':
        entries_qs = entries_qs.exclude(
            Q(process__is_completed_process=True) | Q(process__is_rejected_process=True)
        )

    entries = list(entries_qs.order_by('item__code', 'process__order', 'process__name'))

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="sgi_inventory.pdf"'
    pdf = canvas.Canvas(response, pagesize=A4, pageCompression=1)
    page_width, page_height = A4
    margin = 24
    header_bottom = page_height - 55
    grid_width = page_width - 2 * margin
    grid_height = header_bottom - 22
    cell_width = grid_width / 4
    cell_height = grid_height / 5

    def printable(value, limit=None):
        text = str(value or '').encode('latin-1', 'replace').decode('latin-1')
        if limit and len(text) > limit:
            text = text[:max(0, limit - 3)].rstrip() + '...'
        return text

    page_count = max(1, (len(entries) + 19) // 20)
    for page_index in range(page_count):
        page_entries = entries[page_index * 20:(page_index + 1) * 20]
        pdf.setFillColorRGB(.09, .16, .28)
        pdf.setFont('Helvetica-Bold', 15)
        pdf.drawString(margin, page_height - 29, 'SGI Inventory')
        pdf.setFillColorRGB(.36, .41, .48)
        pdf.setFont('Helvetica', 8.5)
        pdf.drawRightString(page_width - margin, page_height - 28, 'A4 | 20 items per page')

        subtitle_parts = []
        if search:
            subtitle_parts.append(f'Search: {printable(search, 30)}')
        if process_status and process_status != 'all':
            subtitle_parts.append(f'Status: {"Completed" if process_status == "completed" else "Non-Completed"}')
        if process_filter:
            try:
                proc_obj = Process.objects.filter(id=int(process_filter)).first()
                if proc_obj:
                    subtitle_parts.append(f'Process: {printable(proc_obj.name, 20)}')
            except (ValueError, TypeError):
                pass
        if status_filter:
            subtitle_parts.append(f'Item: {"Inactive" if status_filter == "inactive" else "Active"}')

        pdf.drawString(margin, page_height - 43, '  |  '.join(subtitle_parts) or 'Complete inventory stock')

        for index, entry in enumerate(page_entries):
            row, column = divmod(index, 4)
            x = margin + column * cell_width
            y = header_bottom - (row + 1) * cell_height
            pdf.setStrokeColorRGB(.82, .85, .88)
            pdf.setLineWidth(.55)
            pdf.roundRect(x + 2, y + 2, cell_width - 4, cell_height - 4, 3, stroke=1, fill=0)

            image_box_w = cell_width - 14
            image_box_h = 72
            image_y = y + cell_height - 80
            image_drawn = False
            item = entry.item
            if item.image:
                try:
                    with item.image.open('rb') as image_file:
                        image_data = BytesIO(image_file.read())
                    image = ImageReader(image_data)
                    image_w, image_h = image.getSize()
                    scale = min(image_box_w / image_w, image_box_h / image_h)
                    draw_w, draw_h = image_w * scale, image_h * scale
                    pdf.drawImage(image, x + (cell_width - draw_w) / 2, image_y + (image_box_h - draw_h) / 2,
                                  width=draw_w, height=draw_h, preserveAspectRatio=True, mask='auto')
                    image_drawn = True
                except Exception:
                    image_drawn = False
            if not image_drawn:
                pdf.setFillColorRGB(.94, .96, .98)
                pdf.roundRect(x + 10, image_y, image_box_w, image_box_h, 3, stroke=0, fill=1)
                pdf.setFillColorRGB(.48, .53, .60)
                pdf.setFont('Helvetica', 8)
                pdf.drawCentredString(x + cell_width / 2, image_y + image_box_h / 2 - 3, 'No image')

            # Item Code
            pdf.setFillColorRGB(.09, .16, .28)
            pdf.setFont('Helvetica-Bold', 9.5)
            code_lines = _pdf_wrap(printable(item.code), 'Helvetica-Bold', 9.5, cell_width - 14, 2)
            for line_number, line in enumerate(code_lines):
                pdf.drawCentredString(x + cell_width / 2, y + cell_height - 89 - line_number * 10, line)

            # Item Name
            name_y_start = y + cell_height - 89 - len(code_lines) * 10 - 2
            name_lines = _pdf_wrap(printable(item.name), 'Helvetica', 7.5, cell_width - 14, 2)
            pdf.setFont('Helvetica', 7.5)
            for line_number, line in enumerate(name_lines):
                pdf.drawCentredString(x + cell_width / 2, name_y_start - line_number * 8.5, line)

            # Details: Stage, Quantity, Assigned To
            pdf.setFillColorRGB(.30, .35, .42)
            pdf.setFont('Helvetica', 6.2)
            qty_str = f"{entry.quantity:.2f}".rstrip('0').rstrip('.') if entry.quantity is not None else "0"
            stage_name = entry.process.name if entry.process else '-'
            unit_name = item.get_unit_display() if hasattr(item, 'get_unit_display') else (item.unit or '')

            details = [
                f'{printable(stage_name, 16)}  |  Qty: {qty_str} {printable(unit_name, 8)}',
            ]
            if entry.assigned_to:
                details.append(f'Assigned: {printable(entry.assigned_to.name, 22)}')

            detail_y_start = name_y_start - len(name_lines) * 8.5 - 4
            for line_number, detail in enumerate(details):
                pdf.drawCentredString(x + cell_width / 2, detail_y_start - line_number * 7.2, detail)

        pdf.setFillColorRGB(.40, .44, .50)
        pdf.setFont('Helvetica', 8)
        pdf.drawCentredString(page_width / 2, 10, f'Page {page_index + 1} of {page_count}  |  {len(entries)} items')
        pdf.showPage()
    pdf.save()
    return response


@sgi_login_required
def inventory_list(request):
    """Main inventory listing — all items with process-wise stock as separate rows."""
    user = get_sgi_user(request)

    # Filters
    search = request.GET.get('q', '').strip()
    process_filter = request.GET.get('process', '')
    status_filter = request.GET.get('status', 'active')
    process_status = request.GET.get('process_status', 'non_completed')  # Default to non-completed
    per_page = request.GET.get('per_page', _get_default_per_page(request))

    # Get all items with stock - optimize
    entries_qs = ItemProcess.objects.filter(quantity__gt=0).exclude(
        process__is_rejected_process=True
    ).select_related(
        'item', 'process', 'assigned_to'
    ).only(
        'id', 'quantity', 'price', 'assigned_at', 'updated_at',
        'item__id', 'item__code', 'item__name', 'item__is_active', 'item__unit',
        'process__id', 'process__name', 'process__order', 'process__is_completed_process',
        'process__is_rejected_process',
        'assigned_to__id', 'assigned_to__name'
    )

    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )
    if process_filter:
        entries_qs = entries_qs.filter(process_id=int(process_filter))
    if status_filter == 'inactive':
        entries_qs = entries_qs.filter(item__is_active=False)
    elif status_filter:
        entries_qs = entries_qs.filter(item__is_active=True)

    # Filter by process status (completed/non-completed)
    completed = get_completed_process()
    if process_status == 'completed':
        entries_qs = entries_qs.filter(process=completed) if completed else entries_qs.none()
    elif process_status == 'rejected':
        entries_qs = entries_qs.none()
    elif process_status == 'non_completed':
        entries_qs = entries_qs.exclude(
            Q(process__is_completed_process=True) | Q(process__is_rejected_process=True)
        )

    entries_qs = entries_qs.annotate(
        _assigned_sort=Coalesce('assigned_at', 'updated_at')
    ).order_by(F('_assigned_sort').desc(nulls_last=True), '-id')
    inventory_totals = entries_qs.aggregate(quantity=Sum('quantity'), price=Sum('price'))

    # Pagination
    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if per_page == 'all':
        entries = entries_qs.all()
        page_obj = None
        start_index = 1
        end_index = entries.count()
        total_count = entries.count()
    else:
        per_page_int = int(per_page)
        paginator = Paginator(entries_qs, per_page_int)
        page_number = request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        entries = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1
        end_index = min(page_obj.number * per_page_int, paginator.count)
        total_count = paginator.count

    # Get all processes for filter dropdown - optimize
    processes = Process.objects.filter(is_active=True, is_rejected_process=False).order_by('order', 'name').only('id', 'name', 'order')

    context = {
        'entries': entries,
        'processes': processes,
        'search': search,
        'process_filter': process_filter,
        'status_filter': status_filter,
        'process_status': process_status,
        'page_title': 'Inventory',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
        'inventory_total_qty': inventory_totals['quantity'] or 0,
        'inventory_total_price': inventory_totals['price'] or 0,
    }
    return render(request, 'sgierp/inventory/list.html', context)


@sgi_login_required
def add_stock(request):
    """Add initial stock to an existing catalog item."""
    user = get_sgi_user(request)
    items = Item.objects.filter(is_active=True).only(
        'id', 'code', 'name', 'unit', 'image'
    ).order_by('code')
    processes = Process.objects.filter(is_active=True).order_by('order', 'name')
    assignees = Assignee.objects.filter(is_active=True).order_by('name')
    completed = get_completed_process()

    # Build a map: item_id -> list of {process_name, quantity, unit}
    # Only fetch entries with actual stock (quantity > 0) to keep payload small
    stock_entries = ItemProcess.objects.filter(quantity__gt=0).values(
        'item_id', 'process__name', 'quantity', 'item__unit'
    )
    item_stock_map = {}
    for entry in stock_entries:
        iid = entry['item_id']
        if iid not in item_stock_map:
            item_stock_map[iid] = []
        item_stock_map[iid].append({
            'process': entry['process__name'],
            'qty': float(entry['quantity']),
            'unit': entry['item__unit'],
        })

    if request.method == 'POST':
        item_ids = request.POST.getlist('item_ids[]') or ([request.POST.get('item_id')] if request.POST.get('item_id') else [])
        process_id = request.POST.get('process_id')
        quantities = request.POST.getlist('quantities[]') or ([request.POST.get('quantity')] if request.POST.get('quantity') else [])
        assigned_id = request.POST.get('assigned_id')
        price_raw = request.POST.get('price', '').strip()
        remarks = request.POST.get('remarks', '')
        form_data = {
            'item_ids': item_ids,
            'quantities': quantities,
            'rows': [
                {'item_id': row_item, 'quantity': row_quantity}
                for row_item, row_quantity in zip(item_ids, quantities)
            ],
            'process_id': process_id or '',
            'assigned_id': assigned_id or '',
            'remarks': remarks,
        }

        if not item_ids or not process_id or len(item_ids) != len(quantities) or any(not item_id for item_id in item_ids) or any(not quantity for quantity in quantities):
            messages.error(request, 'Select an item and quantity for each row, and choose a process.')
        else:
            try:
                price = float(price_raw) if price_raw else 0
                quantities_decimal = [Decimal(value) for value in quantities]
                if any(qty <= 0 for qty in quantities_decimal) or price < 0:
                    raise ValueError('Quantity must be greater than zero.')
                item_map = {item.id: item for item in Item.objects.filter(id__in=item_ids)}
                process = Process.objects.get(id=int(process_id))
                assignee = Assignee.objects.filter(id=int(assigned_id)).first() if assigned_id else None
                if len(item_map) != len(set(map(int, item_ids))):
                    raise ValueError('One or more selected items are invalid.')
                with transaction.atomic():
                    for item_id_value, qty in zip(item_ids, quantities_decimal):
                        item = item_map[int(item_id_value)]
                        add_initial_stock(item=item, process=process, quantity=qty, assigned_to=assignee,
                            remarks=remarks, performed_by=user, moved_at=timezone.now(), price=price)
                messages.success(request, f'Added stock for {len(item_ids)} item(s) in {process.name}.')
                return redirect('sgierp:inventory')
            except (ValueError, InvalidOperation, Item.DoesNotExist, Process.DoesNotExist) as e:
                messages.error(request, f'Error: {str(e)}')

    # Get selected item from query params
    selected_item_id = request.GET.get('item')
    selected_item = None
    if selected_item_id:
        try:
            selected_item = Item.objects.get(id=int(selected_item_id))
        except (ValueError, Item.DoesNotExist):
            pass

    import json as _json
    item_stock_map_json = _json.dumps(item_stock_map)

    context = {
        'items': items,
        'processes': processes,
        'assignees': assignees,
        'selected_item': selected_item,
        'completed_process': completed,
        'item_stock_map_json': item_stock_map_json,
        'form_data': form_data if request.method == 'POST' else None,
        'page_title': 'Add Stock',
    }
    return render(request, 'sgierp/inventory/add_stock.html', context)


@sgi_login_required
def item_create(request):
    """Create a new item master record in the catalog."""
    user = get_sgi_user(request)

    if request.method == 'POST':
        code = request.POST.get('code', '').strip()
        name = request.POST.get('name', '').strip()
        unit = request.POST.get('unit', 'pcs')
        category = request.POST.get('category', '').strip()
        min_stock_level = request.POST.get('min_stock_level', '')
        is_active = request.POST.get('is_active') == 'on'

        if not code or not name:
            messages.error(request, 'Code and Name are required.')
        else:
            try:
                # Validate and compress image
                if 'image' in request.FILES:
                    image_file = request.FILES['image']
                    if image_file.size > 2.5 * 1024 * 1024:  # 2.5MB
                        messages.error(request, 'Image size must be less than 2.5MB.')
                        context = {'page_title': 'Add Item to Catalog', 'form_data': request.POST}
                        return render(request, 'sgierp/inventory/item_form.html', context)

                # Check if code already exists
                if Item.objects.filter(code__iexact=code).exists() or Machine.objects.filter(code__iexact=code).exists():
                    messages.error(request, f'Code "{code}" is already used by an item or product.')
                else:
                    item = Item.objects.create(
                        code=code,
                        name=name,
                        unit=unit,
                        category=category,
                        min_stock_level=float(min_stock_level) if min_stock_level else None,
                        is_active=is_active,
                        created_by=user,
                    )
                    if 'image' in request.FILES:
                        # Compress image before saving
                        compressed_image = compress_image(request.FILES['image'])
                        from django.core.files.uploadedfile import SimpleUploadedFile
                        item.image = SimpleUploadedFile(
                            request.FILES['image'].name,
                            compressed_image.read(),
                            content_type='image/jpeg'
                        )
                        item.save()
                    messages.success(request, f'Item "{code} - {name}" created successfully.')
                    return redirect('sgierp:item_catalog')
            except ValueError:
                messages.error(request, 'Invalid value for minimum stock level.')

    context = {
        'page_title': 'Add Item to Catalog',
    }
    return render(request, 'sgierp/inventory/item_form.html', context)


@sgi_login_required
@require_POST
@sgi_delete_passcode_required
def item_delete(request, item_id):
    """Delete an item, cascading all dependent records."""
    item = get_object_or_404(Item, id=item_id)

    # Block if item is used in BOM
    from SGIERP.models import MachineBOM, DispatchComponent
    bom_count = MachineBOM.objects.filter(item=item).count()
    if bom_count > 0:
        messages.error(request, f'Cannot delete item "{item.code}" - it is used in {bom_count} machine BOMs.')
        return redirect('sgierp:item_catalog')

    # Cascade: delete stock history records
    history_count = StockHistory.objects.filter(item=item).count()
    StockHistory.objects.filter(item=item).delete()
    StockHistory.objects.filter(to_item=item).delete()

    # Cascade: delete dispatch components referencing this item
    DispatchComponent.objects.filter(item=item).delete()

    # Cascade: delete all item-process entries
    item.process_entries.all().delete()

    item.delete()
    if history_count > 0:
        messages.success(request, f'Item "{item.code}" and its {history_count} history record(s) deleted successfully.')
    else:
        messages.success(request, f'Item "{item.code}" deleted successfully.')
    return redirect('sgierp:item_catalog')


@sgi_login_required
@sgi_login_required
def inventory_entry_edit(request, entry_id):
    """Edit an inventory entry (ItemProcess) and log the change in StockHistory."""
    user = get_sgi_user(request)
    entry = get_object_or_404(
        ItemProcess.objects.select_related('item', 'process', 'assigned_to'),
        id=entry_id,
    )
    next_page = (request.POST.get('next') or request.GET.get('next') or 'inventory').strip()
    processes = Process.objects.filter(
        Q(is_active=True) | Q(id=entry.process_id)
    ).order_by('order', 'name')
    assignee_filter = Q(is_active=True)
    if entry.assigned_to_id:
        assignee_filter |= Q(id=entry.assigned_to_id)
    assignees = Assignee.objects.filter(assignee_filter).order_by('name')

    if request.method == 'POST':
        process_id = request.POST.get('process_id', '').strip()
        qty_raw = request.POST.get('quantity', '').strip()
        price_raw = request.POST.get('price', '').strip()
        assigned_to_id = request.POST.get('assigned_to', '').strip()
        remarks = request.POST.get('remarks', '').strip()

        errors = []
        new_process = None
        if not process_id:
            errors.append('Process is required.')
        else:
            new_process = Process.objects.filter(id=process_id).first()
            if not new_process:
                errors.append('Selected process was not found.')

        try:
            new_qty = Decimal(qty_raw)
            if new_qty < 0:
                raise InvalidOperation()
        except (InvalidOperation, ValueError):
            errors.append('Quantity must be a valid non-negative number.')
            new_qty = entry.quantity

        try:
            new_price = Decimal(price_raw) if price_raw else Decimal('0')
            if new_price < 0:
                raise InvalidOperation()
        except (InvalidOperation, ValueError):
            errors.append('Price must be a valid non-negative number.')
            new_price = entry.price

        new_assignee = None
        if assigned_to_id:
            new_assignee = Assignee.objects.filter(id=assigned_to_id).first()
            if not new_assignee:
                errors.append('Selected assignee was not found.')

        if new_process and (new_process.is_completed_process or new_process.is_rejected_process):
            new_assignee = None

        existing_target = None
        if not errors and new_process and new_process.id != entry.process_id:
            existing_target = ItemProcess.objects.filter(
                item=entry.item,
                process=new_process,
            ).exclude(id=entry.id).first()
            if existing_target and existing_target.quantity > 0:
                errors.append(
                    f"An entry for {entry.item.code} in {new_process.name} already exists "
                    f"({existing_target.quantity} {entry.item.unit}). Use Move Stock to transfer stock."
                )

        if errors:
            for err in errors:
                messages.error(request, err)
            return render(request, 'sgierp/inventory/entry_edit.html', {
                'entry': entry,
                'processes': processes,
                'assignees': assignees,
                'next_page': next_page,
                'form_data': {
                    'process_id': process_id,
                    'quantity': qty_raw,
                    'price': price_raw,
                    'assigned_to': assigned_to_id,
                    'remarks': remarks,
                },
                'page_title': f'Edit Stock — {entry.item.code}',
            })

        old_process = entry.process
        old_qty = entry.quantity
        old_price = entry.price or Decimal('0')
        old_assignee = entry.assigned_to

        changes = []
        if old_process.id != new_process.id:
            changes.append(f"Process: {old_process.name} → {new_process.name}")
        if old_qty != new_qty:
            changes.append(f"Qty: {old_qty.normalize()} → {new_qty.normalize()} {entry.item.unit}")
        old_assignee_id = old_assignee.id if old_assignee else None
        new_assignee_id = new_assignee.id if new_assignee else None
        if old_assignee_id != new_assignee_id:
            changes.append(
                f"Assignee: {old_assignee.name if old_assignee else 'Unassigned'} → "
                f"{new_assignee.name if new_assignee else 'Unassigned'}"
            )
        if old_price != new_price:
            changes.append(f"Price: {old_price.normalize()} → {new_price.normalize()}")

        with transaction.atomic():
            if existing_target and existing_target.quantity == 0:
                existing_target.delete()

            entry.process = new_process
            entry.quantity = new_qty
            entry.price = new_price
            entry.assigned_to = new_assignee
            if new_assignee is None:
                entry.assigned_at = None
            elif old_assignee_id != new_assignee_id or old_process.id != new_process.id:
                entry.assigned_at = timezone.now()
            entry.save()

            if changes or remarks:
                summary = f"{entry.item.code} edited: " + "; ".join(changes) if changes else f"{entry.item.code} edited"
                if remarks:
                    summary = f"{summary} ({remarks})"
                StockHistory.objects.create(
                    item=entry.item,
                    from_process=old_process,
                    to_process=new_process,
                    quantity=new_qty,
                    price=new_price,
                    movement_type='adjustment',
                    from_assignee=old_assignee,
                    to_assignee=new_assignee,
                    item_code_snapshot=entry.item.code,
                    item_name_snapshot=entry.item.name,
                    unit_snapshot=entry.item.unit,
                    from_process_name=old_process.name,
                    to_process_name=new_process.name,
                    from_assignee_name=old_assignee.name if old_assignee else '',
                    to_assignee_name=new_assignee.name if new_assignee else '',
                    performed_by=user,
                    remarks=summary,
                )
                messages.success(request, f'Updated {entry.item.code} ({new_process.name}).')
            else:
                messages.info(request, 'No changes were made.')

        if next_page == 'completed':
            return redirect('sgierp:completed_stock')
        return redirect('sgierp:inventory')

    return render(request, 'sgierp/inventory/entry_edit.html', {
        'entry': entry,
        'processes': processes,
        'assignees': assignees,
        'next_page': next_page,
        'page_title': f'Edit Stock — {entry.item.code}',
    })


@require_POST
@sgi_delete_passcode_required
def inventory_entry_delete(request, entry_id):
    """Delete an inventory entry (ItemProcess), cascading any related stock history."""
    entry = get_object_or_404(ItemProcess, id=entry_id)
    item = entry.item
    process = entry.process
    next_page = (request.POST.get('next') or request.GET.get('next') or 'inventory').strip()

    # Delete history records tied to this item+process combination
    history_qs = StockHistory.objects.filter(
        item=item
    ).filter(
        models.Q(from_process=process) | models.Q(to_process=process)
    )
    history_count = history_qs.count()
    history_qs.delete()

    entry.delete()
    if history_count > 0:
        messages.success(request, f'Inventory entry deleted along with {history_count} related history record(s).')
    else:
        messages.success(request, 'Inventory entry deleted successfully.')
    if next_page == 'completed':
        return redirect('sgierp:completed_stock')
    return redirect('sgierp:inventory')


@sgi_login_required
def item_groups(request):
    """View items grouped by name with total quantities."""
    user = get_sgi_user(request)
    search = request.GET.get('q', '').strip()

    # Group items by name
    items_qs = Item.objects.filter(is_active=True)
    if search:
        items_qs = items_qs.filter(Q(code__icontains=search) | Q(name__icontains=search))
    
    items = items_qs.order_by('name', 'code')

    # Build groups
    groups = {}
    for item in items:
        if item.name not in groups:
            groups[item.name] = {
                'name': item.name,
                'items': [],
                'total_quantity': 0,
            }
        
        # Calculate total quantity for this item
        total_qty = item.process_entries.aggregate(total=Sum('quantity'))['total'] or 0
        groups[item.name]['items'].append({
            'item': item,
            'total_quantity': total_qty,
        })
        groups[item.name]['total_quantity'] += total_qty

    # Convert to list and sort by total quantity
    group_list = sorted(groups.values(), key=lambda x: x['total_quantity'], reverse=True)

    context = {
        'groups': group_list,
        'search': search,
        'page_title': 'Item Groups',
    }
    return render(request, 'sgierp/inventory/groups.html', context)


@sgi_login_required
def item_edit(request, item_id):
    """Edit an existing item master record."""
    user = get_sgi_user(request)
    item = get_object_or_404(Item, id=item_id)

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        unit = request.POST.get('unit', 'pcs')
        category = request.POST.get('category', '').strip()
        min_stock_level = request.POST.get('min_stock_level', '')
        is_active = request.POST.get('is_active') == 'on'

        if not name:
            messages.error(request, 'Name is required.')
        else:
            try:
                # Validate and compress image
                if 'image' in request.FILES:
                    image_file = request.FILES['image']
                    if image_file.size > 2.5 * 1024 * 1024:  # 2.5MB
                        messages.error(request, 'Image size must be less than 2.5MB.')
                        context = {'item': item, 'page_title': f'Edit {item.code}', 'form_data': request.POST}
                        return render(request, 'sgierp/inventory/item_form.html', context)

                item.name = name
                item.unit = unit
                item.category = category
                item.min_stock_level = float(min_stock_level) if min_stock_level else None
                item.is_active = is_active
                if 'image' in request.FILES:
                    # Compress image before saving
                    compressed_image = compress_image(request.FILES['image'])
                    from django.core.files.uploadedfile import SimpleUploadedFile
                    item.image = SimpleUploadedFile(
                        request.FILES['image'].name,
                        compressed_image.read(),
                        content_type='image/jpeg'
                    )
                item.save()
                messages.success(request, f'Item "{item.code}" updated successfully.')
                return redirect('sgierp:item_catalog')
            except ValueError:
                messages.error(request, 'Invalid value for minimum stock level.')

    context = {
        'item': item,
        'page_title': f'Edit {item.code}',
    }
    return render(request, 'sgierp/inventory/item_form.html', context)


@sgi_login_required
def item_detail(request, item_id):
    """Item master detail with all process entries and history."""
    item = get_object_or_404(Item, id=item_id)
    user = get_sgi_user(request)
    completed = get_completed_process()
    per_page = request.GET.get('per_page', _get_default_per_page(request))

    # Process-wise stock summary for this item
    process_stock = []
    for entry in item.process_entries.filter(quantity__gt=0).exclude(
        process__is_rejected_process=True
    ).select_related('process', 'assigned_to'):
        process_stock.append({
            'process_id': entry.process.id,
            'process_name': entry.process.name,
            'total': entry.quantity,
            'price': entry.price,
            'is_completed_process': entry.process.is_completed_process,
            'is_rejected_process': entry.process.is_rejected_process,
            'assigned_to': entry.assigned_to.name if entry.assigned_to else None,
            'assigned_at': entry.assigned_at,
        })

    # Item-specific stock history with pagination
    item_history_qs = StockHistory.objects.filter(
        item=item
    ).select_related('from_process', 'to_process', 'to_item', 'performed_by').order_by('-created_at')
    item_history_filters = {key: request.GET.get(key, '') for key in ('date_from', 'date_to', 'from_process', 'to_process', 'from_assignee', 'to_assignee')}
    for key, lookup in [('date_from', 'created_at__date__gte'), ('date_to', 'created_at__date__lte'), ('from_process', 'from_process_id'), ('to_process', 'to_process_id'), ('from_assignee', 'from_assignee_id'), ('to_assignee', 'to_assignee_id')]:
        if item_history_filters[key]: item_history_qs = item_history_qs.filter(**{lookup: item_history_filters[key]})
    item_history_totals = item_history_qs.aggregate(quantity=Sum('quantity'), price=Sum('price'))
    process_stock_total = sum((row['total'] for row in process_stock), 0)
    process_stock_price_total = sum((row['price'] for row in process_stock), 0)

    if per_page == 'all':
        item_history = item_history_qs.all()
        page_obj = None
        start_index = 1
        end_index = item_history.count()
        total_count = item_history.count()
    else:
        per_page_int = int(per_page)
        paginator = Paginator(item_history_qs, per_page_int)
        page_number = request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        item_history = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1
        end_index = min(page_obj.number * per_page_int, paginator.count)
        total_count = paginator.count

    context = {
        'item': item,
        'process_stock': process_stock,
        'item_history': item_history,
        'item_history_totals': item_history_totals,
        'history_filters': item_history_filters,
        'processes': Process.objects.filter(is_active=True).order_by('order', 'name'),
        'assignees': Assignee.objects.filter(is_active=True).order_by('name'),
        'process_stock_total': process_stock_total,
        'process_stock_price_total': process_stock_price_total,
        'completed_process': completed,
        'page_title': f'{item.code} - {item.name}',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    }
    return render(request, 'sgierp/inventory/item_detail.html', context)


@sgi_login_required
def stock_move_view(request):
    """Move stock from one process to another."""
    user = get_sgi_user(request)
    items = Item.objects.filter(is_active=True).only(
        'id', 'code', 'name', 'unit', 'image'
    ).order_by('code')
    # Get all processes including Completed, regardless of active status
    processes = list(Process.objects.all().order_by('order', 'name'))
    assignees = Assignee.objects.filter(is_active=True).order_by('name')
    completed = get_completed_process()

    selected_item = None
    selected_source_process = None
    selected_stock_entry = None

    # Get selected item and process from query params
    item_id = request.GET.get('item')
    process_id = request.GET.get('process')
    entry_id = request.GET.get('entry')

    if item_id:
        try:
            selected_item = Item.objects.get(id=int(item_id))
            # Default to the first available stock entry; completed/rejected stock can be moved back too.
            stock_entry = selected_item.process_entries.filter(
                quantity__gt=0
            ).select_related('process').first()
            if stock_entry:
                selected_stock_entry = stock_entry
                selected_source_process = stock_entry.process
        except (ValueError, Item.DoesNotExist):
            pass

    if entry_id:
        try:
            selected_stock_entry = ItemProcess.objects.select_related('item', 'process', 'assigned_to').get(
                id=int(entry_id), quantity__gt=0
            )
            selected_item = selected_stock_entry.item
            selected_source_process = selected_stock_entry.process
        except (ValueError, ItemProcess.DoesNotExist):
            pass

    if process_id:
        try:
            selected_source_process = Process.objects.get(id=int(process_id))
            if selected_item:
                selected_stock_entry = selected_item.process_entries.filter(
                    process=selected_source_process,
                    quantity__gt=0,
                ).select_related('process', 'assigned_to').first()
        except (ValueError, Process.DoesNotExist):
            pass

    # Single query: fetch all stock entries with quantity > 0, grouped by item.
    # This replaces the N+1 loop (one DB query per item) with a single bulk query.
    from collections import defaultdict
    all_stock_entries = ItemProcess.objects.filter(
        quantity__gt=0
    ).select_related('item', 'process', 'assigned_to').order_by('item__code')
    stock_map = defaultdict(list)
    for entry in all_stock_entries:
        stock_map[entry.item_id].append(entry)

    # Build items_with_stock: only items that actually have stock, no extra queries.
    items_with_stock = [
        {'item': item, 'stock_entries': stock_map.get(item.id, [])}
        for item in items
        if stock_map.get(item.id)
    ]

    if request.method == 'POST':
        item_ids = request.POST.getlist('item_ids[]') or ([request.POST.get('item_id')] if request.POST.get('item_id') else [])
        quantities = request.POST.getlist('quantities[]') or ([request.POST.get('quantity')] if request.POST.get('quantity') else [])
        source_process_ids = request.POST.getlist('source_process_ids[]')
        source_assignee_ids = request.POST.getlist('source_assignee_ids[]')
        item_id = item_ids[0] if item_ids else ''
        source_process_id = request.POST.get('source_process_id')  # Hidden field from item selection
        to_process_id = request.POST.get('to_process_id')
        quantity = quantities[0].strip() if quantities else ''
        to_assigned_id = request.POST.get('to_assigned', '').strip()
        notes = request.POST.get('notes', '').strip()
        change_unit = request.POST.get('change_unit') == 'on'
        target_item_id = request.POST.get('target_item_id', '').strip()
        target_quantity = request.POST.get('target_quantity', '').strip()
        price_raw = request.POST.get('price', '').strip()
        form_data = {
            'item_id': item_id,
            'quantity': quantity,
            'source_process_id': source_process_id or '',
            'source_assignee_id': source_assignee_ids[0] if source_assignee_ids else '',
            'to_process_id': to_process_id or '',
            'to_assigned': to_assigned_id,
            'rows': [
                {'item_id': row_item, 'quantity': row_quantity,
                 'source_process_id': source_process_ids[index] if index < len(source_process_ids) else source_process_id or '',
                 'source_assignee_id': source_assignee_ids[index] if index < len(source_assignee_ids) else ''}
                for index, (row_item, row_quantity) in enumerate(zip(item_ids, quantities))
            ],
        }

        errors = []
        if not item_ids or any(not value for value in item_ids):
            errors.append('Select an item for each row.')
        if not source_process_id:
            errors.append('Source process is required.')
        if len(item_ids) != len(quantities) or any(not value.strip() for value in quantities):
            errors.append('Enter a quantity for each item.')
        if not to_process_id:
            errors.append('Destination process is required.')
        if len(item_ids) > 1 and change_unit:
            errors.append('Unit conversion can only be done for one item at a time.')
        if len(item_ids) > 1:
            if len(source_process_ids) != len(item_ids) or any(str(value) != str(source_process_id) for value in source_process_ids):
                errors.append('All items must have the same source process.')
            if len(source_assignee_ids) != len(item_ids) or any(str(value or '') != str(source_assignee_ids[0] or '') for value in source_assignee_ids):
                errors.append('All items must have the same source assignee as the first item.')
            try:
                source_entries = {
                    entry.item_id: entry for entry in ItemProcess.objects.filter(
                        item_id__in=item_ids, process_id=source_process_id, quantity__gt=0
                    ).select_related('assigned_to')
                }
                first_source = source_entries.get(int(item_ids[0]))
                if not first_source or any(int(value) not in source_entries for value in item_ids):
                    errors.append('Each item must have stock in the selected source process.')
                elif any(source_entries[int(value)].assigned_to_id != first_source.assigned_to_id for value in item_ids):
                    errors.append('Each item must have the same source assignee as the first item.')
            except (ValueError, TypeError):
                errors.append('One or more item selections are invalid.')
        
        if change_unit:
            if not target_item_id:
                errors.append('Target item is required for conversion.')
            if not target_quantity:
                errors.append('Target quantity is required for conversion.')

        if errors:
            for e in errors:
                messages.error(request, e)
            return render(request, 'sgierp/inventory/stock_move.html', {
                'items': items_with_stock,
                'processes': processes,
                'assignees': assignees,
                'selected_item': selected_item,
                'selected_source_process': selected_source_process,
                'selected_stock_entry': selected_stock_entry,
                'form_data': form_data,
                'page_title': 'Stock Movement',
            })

        try:
            qty = float(quantity)
            price = float(price_raw) if price_raw else 0
            if qty <= 0 or price < 0:
                raise ValueError("Quantity must be positive")
        except ValueError:
            messages.error(request, 'Invalid quantity. Must be a positive number.')
            return render(request, 'sgierp/inventory/stock_move.html', {
                'items': items_with_stock,
                'processes': processes,
                'assignees': assignees,
                'selected_item': selected_item,
                'selected_source_process': selected_source_process,
                'selected_stock_entry': selected_stock_entry,
                'form_data': form_data,
                'page_title': 'Stock Movement',
            })

        try:
            target_qty = float(target_quantity) if target_quantity else qty
        except ValueError:
            messages.error(request, 'Invalid target quantity. Must be a positive number.')
            return render(request, 'sgierp/inventory/stock_move.html', {
                'items': items_with_stock,
                'processes': processes,
                'assignees': assignees,
                'selected_item': selected_item,
                'selected_source_process': selected_source_process,
                'selected_stock_entry': selected_stock_entry,
                'form_data': form_data,
                'page_title': 'Stock Movement',
            })

        try:
            if change_unit:
                # Conversion mode - optimize with bulk queries
                from SGIERP.services import convert_item
                
                required_ids = [int(item_id), int(target_item_id), int(source_process_id), int(to_process_id)]
                items = Item.objects.filter(id__in=[int(item_id), int(target_item_id)])
                processes = Process.objects.filter(id__in=[int(source_process_id), int(to_process_id)])
                
                items_map = {item.id: item for item in items}
                processes_map = {proc.id: proc for proc in processes}
                
                source_item = items_map.get(int(item_id))
                target_item = items_map.get(int(target_item_id))
                source_process = processes_map.get(int(source_process_id))
                target_process = processes_map.get(int(to_process_id))
                to_assigned = Assignee.objects.filter(id=int(to_assigned_id)).first() if to_assigned_id else None
                
                if not all([source_item, target_item, source_process, target_process]):
                    messages.error(request, 'Invalid selection. Please check your inputs.')
                    return redirect('sgierp:stock_move')
                
                convert_item(
                    source_item=source_item,
                    target_item=target_item,
                    source_process=source_process,
                    target_process=target_process,
                    source_quantity=qty,
                    target_quantity=target_qty,
                    assigned_to=to_assigned,
                    remarks=notes,
                    performed_by=user,
                    price=price,
                )
                messages.success(request, f'Converted {qty} {source_item.unit} of {source_item.code} @ {source_process.name} to {target_qty} {target_item.unit} of {target_item.code} @ {target_process.name}.')
            else:
                # Normal move mode
                to_assigned = Assignee.objects.filter(id=int(to_assigned_id)).first() if to_assigned_id else None
                with transaction.atomic():
                    for move_item_id, move_quantity in zip(item_ids, quantities):
                        move_stock(
                            item_id=int(move_item_id),
                            source_process_id=int(source_process_id),
                            destination_process_id=int(to_process_id),
                            quantity=float(move_quantity),
                            assigned_to=to_assigned,
                            remarks=notes,
                            performed_by=user,
                            price=price,
                        )
                messages.success(request, f'Stock moved successfully for {len(item_ids)} item(s).')
            
            return redirect('sgierp:inventory')
        except (ValueError, Item.DoesNotExist, Process.DoesNotExist, ValidationError) as e:
            messages.error(request, f'Error: {str(e)}')
        except Exception as e:
            messages.error(request, f'Unexpected error: {str(e)}')

    return render(request, 'sgierp/inventory/stock_move.html', {
        'items': items_with_stock,
        'processes': processes,
        'assignees': assignees,
        'selected_item': selected_item,
        'selected_source_process': selected_source_process,
        'selected_stock_entry': selected_stock_entry,
        'form_data': form_data if request.method == 'POST' else None,
        'completed_process': completed,
        'page_title': 'Stock Movement',
    })


@sgi_login_required
def process_wise_stock(request):
    """Process-wise stock view — shows stock by process in tabs."""
    processes = Process.objects.filter(is_active=True, is_rejected_process=False).order_by('order')
    search = request.GET.get('q', '').strip()
    selected_process_id = request.GET.get('process', '').strip()

    # Get all entries with stock
    entries_qs = ItemProcess.objects.filter(
        quantity__gt=0
    ).exclude(process__is_rejected_process=True).select_related('item', 'process', 'assigned_to')

    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )

    if selected_process_id:
        entries_qs = entries_qs.filter(process_id=int(selected_process_id))

    # Group by process
    from collections import defaultdict
    process_map = defaultdict(lambda: {'process': None, 'entries': [], 'total': 0, 'price_total': 0})
    for entry in entries_qs:
        key = entry.process_id
        process_map[key]['process'] = entry.process
        process_map[key]['entries'].append(entry)
        process_map[key]['total'] += entry.quantity
        process_map[key]['price_total'] += entry.price

    process_data = sorted(process_map.values(), key=lambda x: x['process'].order if x['process'] else 999)

    return render(request, 'sgierp/inventory/process_wise.html', {
        'process_data': process_data,
        'processes': processes,
        'selected_process_id': int(selected_process_id) if selected_process_id else None,
        'page_title': 'Stock by Process',
    })


@sgi_login_required
def assignee_wise_stock(request):
    """Assignee-wise stock view — shows stock by assignee in tabs."""
    assignees = Assignee.objects.filter(is_active=True).order_by('name')
    search = request.GET.get('q', '').strip()
    selected_assignee_id = request.GET.get('assignee', '').strip()

    # Get all entries with stock and assignments
    entries_qs = ItemProcess.objects.filter(
        quantity__gt=0,
        assigned_to__isnull=False
    ).select_related('item', 'process', 'assigned_to')

    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )

    if selected_assignee_id:
        entries_qs = entries_qs.filter(assigned_to_id=int(selected_assignee_id))

    # Group by assignee
    from collections import defaultdict
    assignee_map = defaultdict(lambda: {'assignee': None, 'entries': [], 'total': 0, 'price_total': 0})
    for entry in entries_qs:
        key = entry.assigned_to_id
        assignee_map[key]['assignee'] = entry.assigned_to
        assignee_map[key]['entries'].append(entry)
        assignee_map[key]['total'] += entry.quantity
        assignee_map[key]['price_total'] += entry.price

    assignee_data = sorted(assignee_map.values(), key=lambda x: x['assignee'].name if x['assignee'] else '')

    return render(request, 'sgierp/inventory/assignee_wise.html', {
        'assignee_data': assignee_data,
        'assignees': assignees,
        'selected_assignee_id': int(selected_assignee_id) if selected_assignee_id else None,
        'page_title': 'Stock by Assignee',
    })


def _render_entity_history(request, history_qs, entity_name, entity_type, entity_phone=None):
    search = request.GET.get('q', '').strip()
    filters = {key: request.GET.get(key, '') for key in ('date_from', 'date_to', 'from_process', 'to_process', 'from_assignee', 'to_assignee')}
    for key, lookup in [('date_from', 'created_at__date__gte'), ('date_to', 'created_at__date__lte'), ('from_process', 'from_process_id'), ('to_process', 'to_process_id'), ('from_assignee', 'from_assignee_id'), ('to_assignee', 'to_assignee_id')]:
        if filters[key]: history_qs = history_qs.filter(**{lookup: filters[key]})
    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if search:
        history_qs = history_qs.filter(
            Q(item_code_snapshot__icontains=search) |
            Q(item_name_snapshot__icontains=search) |
            Q(remarks__icontains=search)
        )
    history_totals = history_qs.aggregate(quantity=Sum('quantity'), price=Sum('price'))
    history_qs = history_qs.select_related(
        'item', 'from_process', 'to_process', 'from_assignee', 'to_assignee', 'performed_by'
    ).order_by('-created_at', '-id')

    if per_page == 'all':
        history = history_qs
        page_obj = None
        total_count = history_qs.count()
        start_index = 1 if total_count else 0
        end_index = total_count
    else:
        per_page_int = int(per_page)
        paginator = Paginator(history_qs, per_page_int)
        page_obj = paginator.get_page(request.GET.get('page', 1))
        history = page_obj.object_list
        total_count = paginator.count
        start_index = (page_obj.number - 1) * per_page_int + 1 if total_count else 0
        end_index = min(page_obj.number * per_page_int, total_count)

    return render(request, 'sgierp/inventory/entity_history.html', {
        'history': history,
        'entity_name': entity_name,
        'entity_type': entity_type,
        'entity_phone': entity_phone,
        'search': search,
        'history_filters': filters,
        'history_totals': history_totals,
        'processes': Process.objects.filter(is_active=True).order_by('order', 'name'),
        'assignees': Assignee.objects.filter(is_active=True).order_by('name'),
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
        'page_title': f'{entity_type} History — {entity_name}',
    })


@sgi_login_required
def process_history(request, process_id):
    """Show stock history where a process appears as either source or destination."""
    process = get_object_or_404(Process, id=process_id)
    history_qs = StockHistory.objects.filter(
        Q(from_process=process) | Q(to_process=process) |
        Q(from_process_name__iexact=process.name) | Q(to_process_name__iexact=process.name)
    )
    return _render_entity_history(request, history_qs, process.name, 'Process')


@sgi_login_required
def assignee_history(request, assignee_id):
    """Show stock history where an assignee appears as either source or destination."""
    assignee = get_object_or_404(Assignee, id=assignee_id)
    history_qs = StockHistory.objects.filter(
        Q(from_assignee=assignee) | Q(to_assignee=assignee) |
        Q(from_assignee_name__iexact=assignee.name) | Q(to_assignee_name__iexact=assignee.name)
    )
    return _render_entity_history(request, history_qs, assignee.name, 'Assignee', assignee.phone)


@sgi_login_required
def completed_stock(request):
    """Show paginated stock totals in the Completed process."""
    completed = get_completed_process()
    search = request.GET.get('q', '').strip()

    entries_qs = ItemProcess.objects.filter(
        process=completed, quantity__gt=0
    ).select_related('item')

    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )

    # Aggregate by item
    from collections import defaultdict
    items_map = defaultdict(lambda: {'item': None, 'entries': [], 'total': 0, 'assigned_at': None})
    for entry in entries_qs:
        key = entry.item_id
        items_map[key]['item'] = entry.item
        items_map[key]['entries'].append(entry)
        items_map[key]['total'] += entry.quantity
        items_map[key]['price'] = entry.price
        entry_assigned_time = entry.assigned_at or entry.updated_at
        current_assigned = items_map[key].get('assigned_at')
        if not current_assigned or (entry_assigned_time and entry_assigned_time > current_assigned):
            items_map[key]['assigned_at'] = entry_assigned_time

    all_completed_items = sorted(
        items_map.values(),
        key=lambda x: (x['assigned_at'] is not None, x['assigned_at']),
        reverse=True,
    )
    total_items = len(all_completed_items)
    total_qty = sum(entry['total'] for entry in all_completed_items)
    total_price = sum(entry['price'] for entry in all_completed_items)

    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if per_page == 'all':
        completed_items = all_completed_items
        page_obj = None
        start_index = 1 if total_items else 0
        end_index = total_items
        total_count = total_items
    else:
        per_page_int = int(per_page)
        paginator = Paginator(all_completed_items, per_page_int)
        page_obj = paginator.get_page(request.GET.get('page', 1))
        completed_items = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1 if total_items else 0
        end_index = min(page_obj.number * per_page_int, total_items)
        total_count = total_items

    return render(request, 'sgierp/inventory/completed.html', {
        'completed_process': completed,
        'completed_items': completed_items,
        'total_items': total_items,
        'total_qty': total_qty,
        'total_price': total_price,
        'search': search,
        'page_title': 'Completed Stock',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    })


@sgi_login_required
def rejected_stock(request):
    """Show paginated stock totals in the special Rejected process."""
    rejected = get_rejected_process()
    search = request.GET.get('q', '').strip()
    entries_qs = ItemProcess.objects.filter(
        process=rejected, quantity__gt=0
    ).select_related('item')
    if search:
        entries_qs = entries_qs.filter(
            Q(item__code__icontains=search) | Q(item__name__icontains=search)
        )

    from collections import defaultdict
    items_map = defaultdict(lambda: {'item': None, 'entries': [], 'total': 0})
    for entry in entries_qs:
        items_map[entry.item_id]['item'] = entry.item
        items_map[entry.item_id]['entries'].append(entry)
        items_map[entry.item_id]['total'] += entry.quantity
        items_map[entry.item_id]['price'] = entry.price

    all_rejected_items = sorted(items_map.values(), key=lambda row: row['item'].code)
    total_items = len(all_rejected_items)
    total_qty = sum(row['total'] for row in all_rejected_items)
    total_price = sum(row['price'] for row in all_rejected_items)
    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if per_page == 'all':
        rejected_items = all_rejected_items
        page_obj = None
        start_index = 1 if total_items else 0
        end_index = total_items
        total_count = total_items
    else:
        per_page_int = int(per_page)
        paginator = Paginator(all_rejected_items, per_page_int)
        page_obj = paginator.get_page(request.GET.get('page', 1))
        rejected_items = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1 if total_items else 0
        end_index = min(page_obj.number * per_page_int, total_items)
        total_count = total_items

    return render(request, 'sgierp/inventory/rejected.html', {
        'rejected_process': rejected,
        'rejected_items': rejected_items,
        'total_items': total_items,
        'total_qty': total_qty,
        'total_price': total_price,
        'search': search,
        'page_title': 'Rejected Stock',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    })


@sgi_login_required
@sgi_login_required
def stock_history(request):
    """Stock History page — all stock movements and assignments."""
    search = request.GET.get('q', '').strip()
    movement_type = request.GET.get('type', '')
    history_filters = {
        'date_from': request.GET.get('date_from', ''),
        'date_to': request.GET.get('date_to', ''),
        'from_process': request.GET.getlist('from_process'),
        'to_process': request.GET.getlist('to_process'),
        'from_assignee': request.GET.getlist('from_assignee'),
        'to_assignee': request.GET.getlist('to_assignee'),
    }
    per_page = request.GET.get('per_page', _get_default_per_page(request))

    history_qs = StockHistory.objects.select_related(
        'item', 'from_process', 'to_process', 'performed_by'
    ).order_by('-created_at')

    if search:
        history_qs = history_qs.filter(
            Q(item_code_snapshot__icontains=search) |
            Q(item_name_snapshot__icontains=search) |
            Q(to_item_code_snapshot__icontains=search) |
            Q(to_item_name_snapshot__icontains=search) |
            Q(from_process_name__icontains=search) |
            Q(to_process_name__icontains=search) |
            Q(from_assignee_name__icontains=search) |
            Q(to_assignee_name__icontains=search) |
            Q(movement_type__icontains=search) |
            Q(remarks__icontains=search) |
            Q(unit_snapshot__icontains=search) |
            Q(quantity__icontains=search) |
            Q(performed_by__username__icontains=search) |
            Q(performed_by__first_name__icontains=search) |
            Q(performed_by__last_name__icontains=search)
        )

    if movement_type:
        history_qs = history_qs.filter(movement_type=movement_type)
    if history_filters['date_from']:
        try:
            dt_from = datetime.strptime(history_filters['date_from'], '%Y-%m-%d')
            dt_from = timezone.make_aware(datetime.combine(dt_from, dt_time.min))
            history_qs = history_qs.filter(created_at__gte=dt_from)
        except (ValueError, TypeError):
            pass
    if history_filters['date_to']:
        try:
            dt_to = datetime.strptime(history_filters['date_to'], '%Y-%m-%d')
            dt_to = timezone.make_aware(datetime.combine(dt_to, dt_time.max))
            history_qs = history_qs.filter(created_at__lte=dt_to)
        except (ValueError, TypeError):
            pass
    for key, lookup in [('from_process', 'from_process_id__in'), ('to_process', 'to_process_id__in'), ('from_assignee', 'from_assignee_id__in'), ('to_assignee', 'to_assignee_id__in')]:
        selected_ids = [value for value in history_filters[key] if value.isdigit()]
        if selected_ids: history_qs = history_qs.filter(**{lookup: selected_ids})
    history_totals = history_qs.aggregate(quantity=Sum('quantity'), price=Sum('price'))

    # Pagination
    if per_page == 'all':
        history = history_qs.all()
        page_obj = None
        start_index = 1
        end_index = history.count()
        total_count = history.count()
    else:
        per_page_int = int(per_page)
        paginator = Paginator(history_qs, per_page_int)
        page_number = request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        history = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1
        end_index = min(page_obj.number * per_page_int, paginator.count)
        total_count = paginator.count

    context = {
        'history': history,
        'page_obj': page_obj,
        'search': search,
        'movement_type': movement_type,
        'filter_active': bool(movement_type or history_filters['date_from'] or history_filters['date_to'] or any(history_filters[key] for key in ('from_process', 'to_process', 'from_assignee', 'to_assignee'))),
        'history_filters': history_filters,
        'history_totals': history_totals,
        'processes': Process.objects.filter(is_active=True).order_by('order', 'name'),
        'assignees': Assignee.objects.filter(is_active=True).order_by('name'),
        'page_title': 'Stock History',
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    }
    return render(request, 'sgierp/inventory/history.html', context)

