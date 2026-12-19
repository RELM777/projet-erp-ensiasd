from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tools.binary import BinaryBytes

from .common import EnsiasdCommon, make_pdf


@tagged('post_install', '-at_install', 'ensiasd')
class TestEnsiasdAccess(EnsiasdCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Cours = cls.env['ensiasd.cours']
        pdf = BinaryBytes(make_pdf([["Support"]]), filename='s.pdf')
        cls.cours_ml_published = Cours.create({
            'name': "ML publié", 'module_id': cls.module_ml.id, 'teacher_id': cls.teacher.id,
            'document': pdf, 'summary': "<p>Résumé</p>", 'summary_state': 'done', 'is_published': True})
        cls.cours_ml_draft = Cours.create({
            'name': "ML brouillon", 'module_id': cls.module_ml.id, 'teacher_id': cls.teacher.id})
        cls.cours_crypto_published = Cours.create({
            'name': "Crypto publié", 'module_id': cls.module_crypto.id, 'teacher_id': cls.teacher2.id,
            'summary_state': 'done', 'is_published': True})
        Note = cls.env['ensiasd.note']
        cls.note_sd = Note.create({'student_id': cls.student_sd.id, 'module_id': cls.module_ml.id,
                                   'grade_cc': 12, 'grade_exam': 14})
        cls.note_sec = Note.create({'student_id': cls.student_sec.id, 'module_id': cls.module_crypto.id,
                                    'grade_cc': 9, 'grade_exam': 11})

    def test_student_sees_only_published_courses_of_his_filiere(self):
        self.env.invalidate_all()
        visible = self.env['ensiasd.cours'].with_user(self.user_student_sd).search([])
        self.assertEqual(visible, self.cours_ml_published)
        cours = self.cours_ml_published.with_user(self.user_student_sd)
        self.assertIn("Résumé", cours.summary)
        self.assertEqual(cours.teacher_id.display_name, "Rachid OUHAMMOU")
        with self.assertRaises(AccessError):
            self.cours_ml_draft.with_user(self.user_student_sd).read(['name'])

    def test_student_cannot_modify_course_or_read_metrics(self):
        cours = self.cours_ml_published.with_user(self.user_student_sd)
        with self.assertRaises(AccessError):
            cours.write({'summary': "<p>Piraté</p>"})
        with self.assertRaises(AccessError):
            cours.read(['extracted_text'])

    def test_student_reads_only_own_notes(self):
        self.env.invalidate_all()
        notes = self.env['ensiasd.note'].with_user(self.user_student_sd).search([])
        self.assertEqual(notes, self.note_sd)
        with self.assertRaises(AccessError):
            self.note_sd.with_user(self.user_student_sd).write({'grade_exam': 20})

    def test_teacher_grades_only_his_modules(self):
        self.note_sd.with_user(self.user_teacher).write({'grade_exam': 16})
        self.assertEqual(self.note_sd.grade_final, 0.4 * 12 + 0.6 * 16)
        with self.assertRaises(AccessError):
            self.note_sec.with_user(self.user_teacher).write({'grade_exam': 20})

    def test_teacher_cannot_edit_colleague_course(self):
        self.cours_ml_draft.with_user(self.user_teacher).write({'description': "OK"})
        with self.assertRaises(AccessError):
            self.cours_crypto_published.with_user(self.user_teacher).write({'description': "Non"})

    def test_admin_creates_student_and_teacher_accounts(self):
        admin = self.env.ref('base.user_admin')
        student = self.env['res.partner'].create({
            'name': "SEBTI Marouane", 'ensiasd_is_student': True, 'ensiasd_cne': 'D132232006',
            'email': 'marouane.sebti@edu.uiz.ac.ma', 'ensiasd_filiere_id': self.filiere_sd.id})
        student.with_user(admin).action_ensiasd_create_user()
        self.assertTrue(student.user_ids.has_group('ensiasd_scolarite.group_ensiasd_student'))
        teacher = self.env['hr.employee'].create({'name': "Driss MANSOURI", 'ensiasd_is_teacher': True,
                                                  'work_email': 'driss.m@uiz.ac.ma'})
        teacher.with_user(admin).action_ensiasd_create_user()
        self.assertTrue(teacher.user_id.has_group('ensiasd_scolarite.group_ensiasd_teacher'))
        with self.assertRaises(AccessError):
            student.with_user(self.user_teacher).action_ensiasd_create_user()
