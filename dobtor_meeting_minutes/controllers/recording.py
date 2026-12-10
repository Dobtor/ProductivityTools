# -*- coding: utf-8 -*-
"""錄音上傳：以 multipart 直接上傳原始音檔（不轉 base64、可回報上傳進度）。

前端錄音時每 10 分鐘切一段上傳，單次請求很小，不會撞到
Cloudflare（100 MB）或 Odoo（128 MiB）的請求大小上限。
"""
import logging

from psycopg2 import OperationalError

from odoo import _, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)


class MeetingRecordingUpload(http.Controller):

    @http.route('/meeting_minutes/recording/upload', type='http', auth='user',
                methods=['POST'], csrf=True)
    def upload_recording(self, note_id, audio, **post):
        vals = {
            'note_id': note_id,
            'duration': post.get('duration') or 0,
            'file_format': post.get('file_format') or 'webm',
            'record_start': post.get('record_start'),
            'record_end': post.get('record_end'),
            'more': post.get('more'),
        }
        try:
            result = request.env['note.recording']._create_from_upload(vals, audio.read())
        except (UserError, AccessError, ValidationError) as e:
            return request.make_json_response({'error': str(e.args[0] if e.args else e)}, status=400)
        except OperationalError:
            raise   # 同時寫入的衝突：讓 Odoo 自動重試整個請求
        except Exception:
            _logger.exception('Recording upload failed (note %s)', note_id)
            return request.make_json_response({'error': _('Upload failed on the server.')}, status=500)
        return request.make_json_response(result)
