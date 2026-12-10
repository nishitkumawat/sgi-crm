from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('SGIERP', '0028_erpuserprofile_process_alert_interval_days'),
    ]

    operations = [
        migrations.AlterField(
            model_name='erpuserprofile',
            name='process_alert_interval_days',
            field=models.PositiveSmallIntegerField(
                choices=[
                    (0, 'Off'),
                    (1, '1 day'),
                    (2, '2 days'),
                    (3, '3 days'),
                    (4, '4 days'),
                    (5, '5 days'),
                    (6, '6 days'),
                    (7, '7 days'),
                    (15, '15 days'),
                    (30, '30 days'),
                ],
                default=5,
            ),
        ),
    ]
