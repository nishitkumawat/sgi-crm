"""SGIERP Machine views."""
import json
import csv
import re
from urllib.parse import urlencode
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.db.models import Sum, Q
from django.core.paginator import Paginator
from django.views.decorators.http import require_POST
from PIL import Image
import io

from SGIERP.decorators import sgi_login_required, sgi_delete_passcode_required, get_sgi_user
from SGIERP.models import Machine, MachineBOM, Item, MachineDispatch, ItemProcess, ERPConfig
from SGIERP.services import get_completed_process


def _natural_code_key(code):
    """Sort numeric product codes and suffixes in sequence order (4, 4-A, 5)."""
    parts = re.split(r'(\d+)', code.casefold())
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts if part)


def _get_default_per_page(request=None):
    try:
        user = get_sgi_user(request) if request else None
        if user and hasattr(user, 'erp_profile'):
            return user.erp_profile.default_per_page
        return ERPConfig.get_solo().default_per_page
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
def machine_list(request):
    """List all machines."""
    user = get_sgi_user(request)
    search = request.GET.get('q', '').strip()
    per_page = request.GET.get('per_page', _get_default_per_page(request))

    machines_qs = Machine.objects.prefetch_related('bom_items__item')
    if search:
        machines_qs = machines_qs.filter(
            __import__('django.db.models', fromlist=['Q']).Q(code__icontains=search) |
            __import__('django.db.models', fromlist=['Q']).Q(name__icontains=search)
        )
    machines_qs = machines_qs.order_by('code')

    # Pagination
    from django.core.paginator import Paginator
    if per_page == 'all':
        machines = machines_qs.all()
        page_obj = None
        start_index = 1
        end_index = machines.count()
        total_count = machines.count()
    else:
        per_page_int = int(per_page)
        paginator = Paginator(machines_qs, per_page_int)
        page_number = request.GET.get('page', 1)
        page_obj = paginator.get_page(page_number)
        machines = page_obj.object_list
        start_index = (page_obj.number - 1) * per_page_int + 1
        end_index = min(page_obj.number * per_page_int, paginator.count)
        total_count = paginator.count

    dispatch_counts = {}
    bom_counts = {}
    for m in machines:
        dispatch_counts[m.id] = MachineDispatch.objects.filter(machine=m).count()
        bom_counts[m.id] = m.bom_items.count()

    context = {
        'machines': machines,
        'duplicate_machines': Machine.objects.only('id', 'code', 'name').order_by('code'),
        'dispatch_counts': dispatch_counts,
        'bom_counts': bom_counts,
        'bom_count_total': sum(bom_counts.values()),
        'dispatch_count_total': sum(dispatch_counts.values()),
        'search': search,
        'page_title': 'Machines',
        'page_obj': page_obj,
        'per_page': per_page,
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
    }
    return render(request, 'sgierp/machines/list.html', context)


@sgi_login_required
def machine_create(request):
    """Create a new machine with BOM."""
    user = get_sgi_user(request)
    items = Item.objects.filter(is_active=True).order_by('code')

    if request.method == 'POST':
        return _save_machine(request, None)

    duplicate_id = request.GET.get('duplicate', '').strip()
    duplicate_source = Machine.objects.filter(id=duplicate_id).first() if duplicate_id.isdigit() else None
    bom_items = []
    if duplicate_source:
        bom_items = [
            {'item_id': b.item_id, 'item_code': b.item.code,
             'item_name': b.item.name,
             'item_image': b.item.image.url if b.item.image else '',
             'quantity': float(b.quantity_required)}
            for b in sorted(
                duplicate_source.bom_items.select_related('item').all(),
                key=lambda entry: _natural_code_key(entry.item.code),
            )
        ]

    return render(request, 'sgierp/machines/form.html', {
        'machine': None, 'items': items, 'form_data': {},
        'page_title': 'Create Machine', 'bom_json': json.dumps(bom_items),
        'default_per_page': _get_default_per_page(request),
    })


@sgi_login_required
def machine_edit(request, machine_id):
    """Edit existing machine and BOM."""
    machine = get_object_or_404(Machine, id=machine_id)
    user = get_sgi_user(request)
    items = Item.objects.filter(is_active=True).order_by('code')

    if request.method == 'POST':
        return _save_machine(request, machine)

    existing_bom = [
        {'item_id': b.item_id, 'item_code': b.item.code,
         'item_name': b.item.name,
         'item_image': b.item.image.url if b.item.image else '',
         'quantity': float(b.quantity_required)}
        for b in sorted(
            machine.bom_items.select_related('item').all(),
            key=lambda entry: _natural_code_key(entry.item.code),
        )
    ]

    return render(request, 'sgierp/machines/form.html', {
        'machine': machine, 'items': items,
        'page_title': f'Edit {machine.code}',
        'bom_json': json.dumps(existing_bom),
        'default_per_page': _get_default_per_page(request),
    })


@sgi_login_required
@require_POST
@sgi_delete_passcode_required
def machine_delete(request, machine_id):
    """Delete a machine that has no dispatch history."""
    machine = get_object_or_404(Machine, id=machine_id)
    if machine.dispatches.exists():
        messages.error(
            request,
            f'Machine {machine.code} cannot be deleted because it has dispatch history. '
            'Deactivate it from the edit page to keep its records.',
        )
        return redirect('sgierp:machine_detail', machine_id=machine.id)

    code = machine.code
    image = machine.image
    machine.delete()
    if image:
        image.delete(save=False)
    messages.success(request, f'Machine {code} deleted successfully.')
    return redirect('sgierp:machine_list')


def _save_machine(request, machine=None):
    """Shared save logic for create/edit."""
    code = request.POST.get('code', '').strip().upper()
    name = request.POST.get('name', '').strip()
    description = request.POST.get('description', '').strip()
    is_active = request.POST.get('is_active') == 'on'
    bom_data_raw = request.POST.get('bom_data', '[]')

    errors = []
    if not code:
        errors.append('Machine code is required.')
    if not name:
        errors.append('Machine name is required.')

    dup_check = Machine.objects.filter(code=code)
    if machine:
        dup_check = dup_check.exclude(id=machine.id)
    if dup_check.exists():
        errors.append(f'Machine code "{code}" already exists.')
    if Item.objects.filter(code__iexact=code).exists():
        errors.append(f'Code "{code}" is already used by an inventory item.')

    try:
        bom_data = json.loads(bom_data_raw)
    except (json.JSONDecodeError, ValueError):
        bom_data = []
        errors.append('Invalid BOM data.')

    bom_delete_passcode_invalid = False
    if machine and isinstance(bom_data, list):
        existing_item_ids = set(machine.bom_items.values_list('item_id', flat=True))
        submitted_item_ids = {int(entry['item_id']) for entry in bom_data if isinstance(entry, dict) and str(entry.get('item_id', '')).isdigit()}
        if existing_item_ids - submitted_item_ids:
            passcode = request.POST.get('delete_passcode', '')
            config = ERPConfig.get_solo()
            if len(passcode) != 4 or not passcode.isdigit() or not check_password(passcode, config.delete_passcode_hash):
                errors.append('A valid 4-digit delete passcode is required to remove BOM items.')
                bom_delete_passcode_invalid = True

    # Validate BOM
    seen_items = set()
    for entry in bom_data:
        item_id = entry.get('item_id')
        qty = entry.get('quantity', 0)
        if not item_id:
            errors.append('BOM entry missing item.')
        if item_id in seen_items:
            errors.append(f'Duplicate item in BOM.')
        seen_items.add(item_id)
        if not qty or float(qty) <= 0:
            errors.append('BOM quantities must be positive.')

    if errors:
        items = Item.objects.filter(is_active=True).order_by('code')
        for e in errors:
            messages.error(request, e)
        if bom_delete_passcode_invalid and machine:
            bom_data_raw = json.dumps([
                {'item_id': b.item_id, 'item_code': b.item.code, 'item_name': b.item.name,
                 'item_image': b.item.image.url if b.item.image else '', 'quantity': float(b.quantity_required)}
                for b in machine.bom_items.select_related('item').all()
            ])
        return render(request, 'sgierp/machines/form.html', {
            'machine': machine, 'items': items,
            'form_data': request.POST,
            'page_title': f'Edit {machine.code}' if machine else 'Create Machine',
            'bom_json': bom_data_raw,
            'default_per_page': _get_default_per_page(request),
        })

    with transaction.atomic():
        if machine is None:
            machine = Machine(
                created_by=request.user if request.user.is_authenticated else None
            )
        machine.code = code
        machine.name = name
        machine.description = description
        machine.is_active = is_active
        if 'image' in request.FILES:
            image_file = request.FILES['image']
            if image_file.size > 2.5 * 1024 * 1024:  # 2.5MB
                errors.append('Image size must be less than 2.5MB.')
                items = Item.objects.filter(is_active=True).order_by('code')
                for e in errors:
                    messages.error(request, e)
                return render(request, 'sgierp/machines/form.html', {
                    'machine': machine, 'items': items,
                    'form_data': request.POST,
                    'page_title': f'Edit {machine.code}' if machine else 'Create Machine',
                    'bom_json': bom_data_raw,
                    'default_per_page': _get_default_per_page(request),
                })
            # Compress image before saving
            compressed_image = compress_image(image_file)
            from django.core.files.uploadedfile import SimpleUploadedFile
            machine.image = SimpleUploadedFile(
                image_file.name,
                compressed_image.read(),
                content_type='image/jpeg'
            )
        machine.save()

        # Replace BOM
        machine.bom_items.all().delete()
        for entry in bom_data:
            MachineBOM.objects.create(
                machine=machine,
                item_id=entry['item_id'],
                quantity_required=entry['quantity'],
            )

    messages.success(request, f'Machine {code} saved successfully.')
    return redirect('sgierp:machine_detail', machine_id=machine.id)


@sgi_login_required
def machine_detail(request, machine_id):
    """Machine detail with BOM and dispatch history."""
    machine = get_object_or_404(Machine, id=machine_id)
    user = get_sgi_user(request)
    completed = get_completed_process()

    # Keep component order consistent between paginated and All views.
    bom_items_qs = sorted(
        machine.bom_items.select_related('item').all(),
        key=lambda entry: _natural_code_key(entry.item.code),
    )
    bom_search = request.GET.get('q', '').strip()
    if bom_search:
        normalized_search = bom_search.casefold()
        bom_items_qs = [
            entry for entry in bom_items_qs
            if normalized_search in str(entry.item_id).casefold()
            or normalized_search in entry.item.name.casefold()
            or normalized_search in entry.item.code.casefold()
        ]
    # Use the full BOM for the build estimate, even when the table is filtered
    # or paginated. Stock is taken from the completed process, which is what
    # dispatch consumes. Also fetch in-process stock (excluding completed and rejected).
    all_bom_items = list(machine.bom_items.select_related('item').all())
    available_by_item = {}
    in_process_by_item = {}
    if completed and all_bom_items:
        available_by_item = dict(
            ItemProcess.objects.filter(
                process=completed,
                item_id__in=[entry.item_id for entry in all_bom_items],
            ).values('item_id').order_by().annotate(total=Sum('quantity')).values_list('item_id', 'total')
        )
    if all_bom_items:
        in_process_by_item = dict(
            ItemProcess.objects.filter(
                item_id__in=[entry.item_id for entry in all_bom_items],
            ).exclude(
                Q(process__is_completed_process=True) | Q(process__is_rejected_process=True)
            ).values('item_id').order_by().annotate(total=Sum('quantity')).values_list('item_id', 'total')
        )

    readiness_filter = request.GET.get('readiness', 'all')
    readiness_filter = {'insufficient': 'incompleted', 'sufficient': 'completed'}.get(readiness_filter, readiness_filter)
    if readiness_filter not in {'all', 'completed', 'incompleted'}:
        readiness_filter = 'all'
    all_search_matches = bom_items_qs
    completed_count = sum(1 for entry in all_search_matches
                          if (available_by_item.get(entry.item_id) or 0) >= entry.quantity_required)
    incompleted_count = len(all_search_matches) - completed_count
    if readiness_filter == 'completed':
        bom_items_qs = [entry for entry in bom_items_qs
                        if (available_by_item.get(entry.item_id) or 0) >= entry.quantity_required]
    elif readiness_filter == 'incompleted':
        bom_items_qs = [entry for entry in bom_items_qs
                        if (available_by_item.get(entry.item_id) or 0) < entry.quantity_required]

    bom_quantity_total = sum((entry.quantity_required for entry in bom_items_qs), 0)
    per_page = request.GET.get('per_page', _get_default_per_page(request))
    if per_page == 'all':
        bom_items = bom_items_qs
        page_obj = None
        total_count = len(bom_items_qs)
        start_index = 1 if total_count else 0
        end_index = total_count
    else:
        try:
            per_page_int = int(per_page)
            if per_page_int not in (20, 50, 100, 500):
                per_page_int = int(_get_default_per_page(request))
        except (TypeError, ValueError):
            per_page_int = int(_get_default_per_page(request))
        per_page = str(per_page_int)
        paginator = Paginator(bom_items_qs, per_page_int)
        page_obj = paginator.get_page(request.GET.get('page', 1))
        bom_items = page_obj.object_list
        total_count = paginator.count
        start_index = (page_obj.number - 1) * per_page_int + 1 if total_count else 0
        end_index = min(page_obj.number * per_page_int, total_count)
    dispatches = machine.dispatches.select_related('dispatched_by').order_by('-dispatch_date')[:20]
    dispatch_total_count = sum(d.machine_count for d in dispatches)

    max_buildable = None if not all_bom_items else min(
        int(float(available_by_item.get(entry.item_id) or 0) / float(entry.quantity_required))
        for entry in all_bom_items
    )
    max_potential_buildable = None if not all_bom_items else min(
        int((float(available_by_item.get(entry.item_id) or 0) + float(in_process_by_item.get(entry.item_id) or 0)) / float(entry.quantity_required))
        for entry in all_bom_items
    )

    total_parts_required = sum(float(entry.quantity_required) for entry in all_bom_items) if all_bom_items else 0

    # Calculate multi-unit progress bars (up to 10 units)
    # Each bar represents 1 unit dispatch: dark fill = completed %, light fill = in-process %
    unit_progress_bars = []
    if all_bom_items and total_parts_required > 0:
        # Determine how many units have parts in completed or in-process (up to 10)
        max_units_to_check = 10
        raw_unit_data = []
        highest_unit_with_parts = 1

        for u in range(1, max_units_to_check + 1):
            comp_parts = 0.0
            in_proc_parts = 0.0
            for entry in all_bom_items:
                req = float(entry.quantity_required)
                comp = float(available_by_item.get(entry.item_id) or 0)
                in_proc = float(in_process_by_item.get(entry.item_id) or 0)

                # Completed portion for unit u
                comp_for_unit = max(0.0, min(req, comp - (u - 1) * req))
                # Total stock portion for unit u
                total_stock = comp + in_proc
                total_for_unit = max(0.0, min(req, total_stock - (u - 1) * req))
                # In-process portion for unit u
                in_proc_for_unit = max(0.0, total_for_unit - comp_for_unit)

                comp_parts += comp_for_unit
                in_proc_parts += in_proc_for_unit

            comp_pct = min(100.0, max(0.0, (comp_parts / total_parts_required) * 100))
            in_proc_pct = min(100.0 - comp_pct, max(0.0, (in_proc_parts / total_parts_required) * 100))
            tot_pct = comp_pct + in_proc_pct

            if (comp_parts > 0 or in_proc_parts > 0):
                highest_unit_with_parts = u

            raw_unit_data.append({
                'unit_number': u,
                'completed_percent': comp_pct,
                'in_process_percent': in_proc_pct,
                'total_percent': tot_pct,
                'completed_parts': comp_parts,
                'in_process_parts': in_proc_parts,
                'is_fully_completed': comp_pct >= 99.99,
                'is_fully_in_pipeline': tot_pct >= 99.99,
            })

        # Display up to highest unit with parts, or at least max_buildable, capped at 10 (minimum 1)
        target_unit_count = max(1, min(10, max(highest_unit_with_parts, max_buildable or 0)))
        unit_progress_bars = raw_unit_data[:target_unit_count]

    # Legacy readiness for unit 1
    if unit_progress_bars:
        dispatch_readiness_percent = unit_progress_bars[0]['completed_percent']
        completed_parts_count = unit_progress_bars[0]['completed_parts']
    else:
        dispatch_readiness_percent = None
        completed_parts_count = 0

    def enrich_bom_rows(entries):
        rows = []
        for entry in entries:
            avail = available_by_item.get(entry.item_id) or 0
            avail_in_proc = in_process_by_item.get(entry.item_id) or 0
            coverage_percent = (avail / entry.quantity_required * 100) if entry.quantity_required else 0
            units_possible = int(float(avail) / float(entry.quantity_required)) if entry.quantity_required else 0
            display_max = min(units_possible, 20) if units_possible else 0
            rows.append({
                'item': entry.item,
                'quantity_required': entry.quantity_required,
                'available_completed': avail,
                'available_in_process': avail_in_proc,
                'coverage_percent': coverage_percent,
                'units_possible': units_possible,
                'unit_bar_range': range(1, display_max + 1),
                'unit_bar_overflow': units_possible > 20,
            })
        return rows

    enriched_bom = enrich_bom_rows(bom_items)
    export_enriched_bom = enrich_bom_rows(bom_items_qs)
    available_completed_total = sum((available_by_item.get(entry.item_id) or 0 for entry in bom_items_qs), 0)
    available_in_process_total = sum((in_process_by_item.get(entry.item_id) or 0 for entry in bom_items_qs), 0)
    context = {
        'machine': machine,
        'enriched_bom': enriched_bom,
        'export_enriched_bom': export_enriched_bom,
        'bom_quantity_total': bom_quantity_total,
        'available_completed_total': available_completed_total,
        'available_in_process_total': available_in_process_total,
        'dispatches': dispatches,
        'dispatch_total_count': dispatch_total_count,
        'page_title': f'{machine.code} - {machine.name}',
        'page_obj': page_obj,
        'per_page': per_page,
        'default_per_page': _get_default_per_page(request),
        'start_index': start_index,
        'end_index': end_index,
        'total_count': total_count,
        'bom_search': bom_search,
        'readiness_filter': readiness_filter,
        'completed_count': completed_count,
        'incompleted_count': incompleted_count,
        'all_count': len(all_search_matches),
        'bom_export_query': urlencode({'q': bom_search, 'readiness': readiness_filter}),
        'max_buildable': max_buildable,
        'max_potential_buildable': max_potential_buildable,
        'dispatch_readiness_percent': dispatch_readiness_percent,
        'total_parts_required': total_parts_required,
        'completed_parts_count': completed_parts_count,
        'unit_progress_bars': unit_progress_bars,
    }
    return render(request, 'sgierp/machines/detail.html', context)


@sgi_login_required
def machine_bom_export(request, machine_id):
    """Download the filtered machine BOM as an Excel-compatible CSV."""
    machine = get_object_or_404(Machine, id=machine_id)
    bom_items = list(
        sorted(
            machine.bom_items.select_related('item').all(),
            key=lambda entry: _natural_code_key(entry.item.code),
        )
    )
    completed = get_completed_process()
    available_by_item = {}
    if completed and bom_items:
        available_by_item = dict(
            ItemProcess.objects.filter(
                process=completed,
                item_id__in=[entry.item_id for entry in bom_items],
            ).values('item_id').order_by().annotate(total=Sum('quantity')).values_list('item_id', 'total')
        )

    bom_search = request.GET.get('q', '').strip().casefold()
    if bom_search:
        bom_items = [entry for entry in bom_items
                     if bom_search in str(entry.item_id).casefold()
                     or bom_search in entry.item.name.casefold()
                     or bom_search in entry.item.code.casefold()]
    readiness_filter = request.GET.get('readiness', 'all')
    readiness_filter = {'insufficient': 'incompleted', 'sufficient': 'completed'}.get(readiness_filter, readiness_filter)
    if readiness_filter == 'completed':
        bom_items = [entry for entry in bom_items
                     if (available_by_item.get(entry.item_id) or 0) >= entry.quantity_required]
    elif readiness_filter == 'incompleted':
        bom_items = [entry for entry in bom_items
                     if (available_by_item.get(entry.item_id) or 0) < entry.quantity_required]

    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response.write('\ufeff')
    response['Content-Disposition'] = f'attachment; filename="{machine.code}_bom.csv"'
    writer = csv.writer(response)
    writer.writerow(['#', 'Item Code', 'Item Name', 'Quantity / Machine', 'Unit', 'Completed Stock Available', 'Completed'])
    for index, entry in enumerate(bom_items, start=1):
        available = available_by_item.get(entry.item_id) or 0
        writer.writerow([
            index,
            entry.item.code,
            entry.item.name,
            entry.quantity_required,
            entry.item.unit,
            available,
            'Completed' if available >= entry.quantity_required else 'Incompleted',
        ])
    return response

