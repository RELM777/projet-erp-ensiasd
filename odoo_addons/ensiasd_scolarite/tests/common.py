import io

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from odoo.tests import TransactionCase, new_test_user


def make_pdf(pages):
    """Construit un PDF texte de test : une liste de pages, chacune une liste de lignes."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for lines in pages:
        y = 800
        pdf.drawString(40, 820, "ENSIASD Taroudant - Support de cours")  # en-tête répété
        for line in lines:
            pdf.drawString(40, y, line)
            y -= 14
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class EnsiasdCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.filiere_sd = env['ensiasd.filiere'].create({'code': 'SDBDIA', 'name': "Sciences des Données"})
        cls.filiere_sec = env['ensiasd.filiere'].create({'code': 'SITCN', 'name': "Sécurité IT"})

        cls.user_teacher = new_test_user(env, 'prof.ml', groups='ensiasd_scolarite.group_ensiasd_teacher',
                                         name="Rachid OUHAMMOU")
        cls.user_teacher2 = new_test_user(env, 'prof.crypto', groups='ensiasd_scolarite.group_ensiasd_teacher',
                                          name="Hicham AIT LAHCEN")
        Employee = env['hr.employee']
        cls.teacher = Employee.create({'name': "Rachid OUHAMMOU", 'ensiasd_is_teacher': True,
                                       'ensiasd_code': 'P04', 'user_id': cls.user_teacher.id,
                                       'work_email': 'rachid.o@uiz.ac.ma'})
        cls.teacher2 = Employee.create({'name': "Hicham AIT LAHCEN", 'ensiasd_is_teacher': True,
                                        'ensiasd_code': 'P07', 'user_id': cls.user_teacher2.id,
                                        'work_email': 'hicham.a@uiz.ac.ma'})

        Module = env['ensiasd.module']
        cls.module_ml = Module.create({'code': 'M04', 'name': "Machine Learning", 'coefficient': 4,
                                       'teacher_ids': [(4, cls.teacher.id)], 'responsible_id': cls.teacher.id,
                                       'filiere_ids': [(4, cls.filiere_sd.id)]})
        cls.module_crypto = Module.create({'code': 'M08', 'name': "Cryptographie", 'coefficient': 4,
                                           'teacher_ids': [(4, cls.teacher2.id)],
                                           'filiere_ids': [(4, cls.filiere_sec.id)]})
        cls.module_erp = Module.create({'code': 'M03', 'name': "ERP", 'coefficient': 2,
                                        'teacher_ids': [(4, cls.teacher.id)],
                                        'filiere_ids': [(4, cls.filiere_sd.id), (4, cls.filiere_sec.id)]})

        Partner = env['res.partner']
        cls.student_sd = Partner.create({'name': "BOUZID Mehdi", 'ensiasd_is_student': True,
                                         'ensiasd_cne': 'D135158025', 'email': 'mehdi.bouzid@edu.uiz.ac.ma',
                                         'ensiasd_filiere_id': cls.filiere_sd.id})
        cls.student_sec = Partner.create({'name': "DAOUDI Ghita", 'ensiasd_is_student': True,
                                          'ensiasd_cne': 'D132416554', 'email': 'ghita.daoudi@edu.uiz.ac.ma',
                                          'ensiasd_filiere_id': cls.filiere_sec.id})
        cls.user_student_sd = new_test_user(env, 'mehdi.bouzid@edu.uiz.ac.ma',
                                            groups='ensiasd_scolarite.group_ensiasd_student',
                                            partner_id=cls.student_sd.id)
        cls.user_student_sec = new_test_user(env, 'ghita.daoudi@edu.uiz.ac.ma',
                                             groups='ensiasd_scolarite.group_ensiasd_student',
                                             partner_id=cls.student_sec.id)
        env['ir.config_parameter'].sudo().set_str('ensiasd_scolarite.gemini_api_key', 'test-key')
