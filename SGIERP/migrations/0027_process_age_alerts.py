from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('SGIERP', '0026_productionplanitem_tag'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProcessAgeAlert',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('item_code', models.CharField(max_length=50)),
                ('item_name', models.CharField(max_length=200)),
                ('process_name', models.CharField(max_length=100)),
                ('assignee_name', models.CharField(blank=True, default='', max_length=200)),
                ('started_at', models.DateTimeField()),
                ('age_days', models.PositiveSmallIntegerField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('seen_at', models.DateTimeField(blank=True, null=True)),
                ('assignee', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='SGIERP.assignee')),
                ('item', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='SGIERP.item')),
                ('item_process', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='age_alerts', to='SGIERP.itemprocess')),
                ('process', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='SGIERP.process')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sgi_process_age_alerts', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-created_at']},
        ),
        migrations.CreateModel(
            name='ProcessAgeAlertCheck',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('checked_date', models.DateField()),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='sgi_process_age_alert_checks', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name='processagealert',
            constraint=models.UniqueConstraint(fields=('user', 'item_process', 'started_at', 'age_days'), name='sgi_process_age_alert_uniq'),
        ),
        migrations.AddIndex(
            model_name='processagealert',
            index=models.Index(fields=['user', 'seen_at', '-created_at'], name='sgi_age_alert_user_seen_idx'),
        ),
        migrations.AddConstraint(
            model_name='processagealertcheck',
            constraint=models.UniqueConstraint(fields=('user', 'checked_date'), name='sgi_age_alert_check_uniq'),
        ),
    ]
