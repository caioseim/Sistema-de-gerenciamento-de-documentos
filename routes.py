import os
import json
import uuid
import shutil
from datetime import datetime, timedelta
from flask import render_template, request, redirect, url_for, flash, jsonify, send_file
from werkzeug.utils import secure_filename
from app import app
from utils import validate_cpf, format_phone, get_motoristas, save_motorista, get_motorista_by_id, update_motorista, create_backup

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'pdf'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# --- Funções de Utilitário para Ônibus (Recomendado mover para um utils_onibus.py) ---

def get_onibus_lista():
    """Carrega a lista de ônibus do arquivo JSON."""
    onibus_file = 'data/onibus.json'
    if not os.path.exists(onibus_file):
        return []
    try:
        with open(onibus_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, FileNotFoundError):
        return []

def get_onibus_by_id(id):
    """Encontra um ônibus pelo seu ID."""
    onibus_lista = get_onibus_lista()
    for onibus in onibus_lista:
        if onibus.get('id') == id:
            return onibus
    return None

def save_onibus(onibus_data):
    """Salva um novo ônibus na lista."""
    lista = get_onibus_lista()
    lista.append(onibus_data)
    with open('data/onibus.json', 'w', encoding='utf-8') as f:
        json.dump(lista, f, indent=2, ensure_ascii=False)

def calcular_status_documento(data_validade_str):
    """Calcula o status de um documento com base na data de validade."""
    if not data_validade_str:
        return {'text': 'Inválido', 'color': 'secondary'}
    
    try:
        data_validade = datetime.strptime(data_validade_str, '%Y-%m-%d').date()
        hoje = datetime.now().date()
        diferenca = (data_validade - hoje).days

        if diferenca < 0:
            return {'text': 'Vencido', 'color': 'danger'}
        elif diferenca <= 30:
            return {'text': 'Vencendo', 'color': 'warning'}
        else:
            return {'text': 'OK', 'color': 'success'}
    except ValueError:
        return {'text': 'Data Inválida', 'color': 'secondary'}

# --- Rotas Existentes ---

@app.route('/')
def index():
    """Página inicial com estatísticas"""
    motoristas = get_motoristas()
    total_motoristas = len(motoristas)
    
    onibus_lista = get_onibus_lista()
    total_onibus = len(onibus_lista)
    
    # Contar documentos vencidos e a vencer (motoristas e ônibus)
    documentos_vencidos = 0
    documentos_vencendo = 0
    hoje = datetime.now().date()
    
    # --- Verifica documentos dos MOTORISTAS ---
    for motorista in motoristas:
        # Checagem da CNH
        if motorista.get('validade_cnh'):
            try:
                validade = datetime.strptime(motorista['validade_cnh'], '%Y-%m-%d').date()
                if validade < hoje:
                    documentos_vencidos += 1
                elif validade <= hoje + timedelta(days=30):
                    documentos_vencendo += 1
            except ValueError:
                pass
        # Checagem do Curso
        if motorista.get('validade_curso'):
            try:
                validade = datetime.strptime(motorista['validade_curso'], '%Y-%m-%d').date()
                if validade < hoje:
                    documentos_vencidos += 1
                elif validade <= hoje + timedelta(days=30):
                    documentos_vencendo += 1
            except ValueError:
                pass
    
    # --- Verifica documentos dos ÔNIBUS ---
    for onibus in onibus_lista:
        documentos_onibus = ['validade_crlv', 'validade_seguro', 'validade_lit', 'validade_ta_sp']
        for doc in documentos_onibus:
            if onibus.get(doc):
                try:
                    validade = datetime.strptime(onibus[doc], '%Y-%m-%d').date()
                    if validade < hoje:
                        documentos_vencidos += 1
                    elif validade <= hoje + timedelta(days=30):
                        documentos_vencendo += 1
                except ValueError:
                    pass

    stats = {
        'total_motoristas': total_motoristas,
        'total_onibus': total_onibus,
        'documentos_vencidos': documentos_vencidos,
        'documentos_vencendo': documentos_vencendo
    }
    
    return render_template('index.html', stats=stats)

@app.route('/cadastro')
def cadastro():
    """Página de cadastro de motorista"""
    return render_template('cadastro.html')

@app.route('/cadastro', methods=['POST'])
def cadastro_post():
    """Processar cadastro de motorista"""
    try:
        # Validar CPF
        cpf = request.form.get('cpf', '').replace('.', '').replace('-', '')
        if not validate_cpf(cpf):
            flash('CPF inválido', 'error')
            return redirect(url_for('cadastro'))
        
        # Verificar se CPF já existe
        motoristas = get_motoristas()
        for motorista in motoristas:
            if motorista.get('cpf') == cpf:
                flash('CPF já cadastrado', 'error')
                return redirect(url_for('cadastro'))
        
        # Criar ID único
        motorista_id = str(uuid.uuid4())
        
        # Criar pasta do motorista
        motorista_folder = os.path.join(app.config['UPLOAD_FOLDER'], motorista_id)
        os.makedirs(motorista_folder, exist_ok=True)
        os.makedirs(os.path.join(motorista_folder, 'documentos'), exist_ok=True)
        os.makedirs(os.path.join(motorista_folder, 'holerites'), exist_ok=True)
        
        # Dados do motorista
        motorista = {
            'id': motorista_id,
            'nome': request.form.get('nome'),
            'data_nascimento': request.form.get('data_nascimento'),
            'cpf': cpf,
            'celular': format_phone(request.form.get('celular')),
            'tipo_vinculo': request.form.get('tipo_vinculo'),
            'validade_cnh': request.form.get('validade_cnh'),
            'validade_curso': request.form.get('validade_curso'),
            'data_cadastro': datetime.now().isoformat(),
            'status': 'ativo',
            'arquivos': {}
        }
        
        # Upload da foto
        if 'foto' in request.files:
            foto = request.files['foto']
            if foto and foto.filename and allowed_file(foto.filename):
                # Criar nome único para foto
                extensao = foto.filename.rsplit('.', 1)[1].lower()
                filename = f"foto_{motorista_id}.{extensao}"
                foto_path = os.path.join(motorista_folder, filename)
                foto.save(foto_path)
                motorista['arquivos']['foto'] = filename
                app.logger.info(f"Foto salva: {foto_path}")
            else:
                app.logger.warning("Foto não enviada ou formato inválido")
        
        # Upload dos documentos
        documentos = ['cnh', 'curso_passageiro', 'comprovante_residencia']
        for doc in documentos:
            if doc in request.files:
                file = request.files[doc]
                if file and file.filename and allowed_file(file.filename):
                    extensao = file.filename.rsplit('.', 1)[1].lower()
                    filename = f"{doc}_{motorista_id}.{extensao}"
                    file_path = os.path.join(motorista_folder, 'documentos', filename)
                    file.save(file_path)
                    motorista['arquivos'][doc] = filename
                    app.logger.info(f"Documento {doc} salvo: {file_path}")
                else:
                    app.logger.warning(f"Documento {doc} não enviado ou formato inválido")
        
        # Salvar motorista
        save_motorista(motorista)
        
        flash('Motorista cadastrado com sucesso!', 'success')
        return redirect(url_for('motorista', id=motorista_id))
        
    except Exception as e:
        app.logger.error(f"Erro ao cadastrar motorista: {str(e)}")
        flash('Erro ao cadastrar motorista. Tente novamente.', 'error')
        return redirect(url_for('cadastro'))

@app.route('/motorista/<id>')
def motorista(id):
    """Página de detalhes do motorista"""
    motorista = get_motorista_by_id(id)
    if not motorista:
        flash('Motorista não encontrado', 'error')
        return redirect(url_for('index'))
    
    # Verificar vencimentos
    hoje = datetime.now().date()
    alertas = []
    
    if motorista.get('validade_cnh'):
        try:
            validade_cnh = datetime.strptime(motorista['validade_cnh'], '%Y-%m-%d').date()
            if validade_cnh < hoje:
                alertas.append(('CNH vencida', 'danger'))
            elif validade_cnh <= hoje + timedelta(days=30):
                alertas.append(('CNH vence em breve', 'warning'))
        except ValueError:
            pass
    
    if motorista.get('validade_curso'):
        try:
            validade_curso = datetime.strptime(motorista['validade_curso'], '%Y-%m-%d').date()
            if validade_curso < hoje:
                alertas.append(('Curso vencido', 'danger'))
            elif validade_curso <= hoje + timedelta(days=30):
                alertas.append(('Curso vence em breve', 'warning'))
        except ValueError:
            pass
    
    # Listar holerites
    holerites_folder = os.path.join(app.config['UPLOAD_FOLDER'], id, 'holerites')
    holerites = []
    if os.path.exists(holerites_folder):
        for year_folder in os.listdir(holerites_folder):
            year_path = os.path.join(holerites_folder, year_folder)
            if os.path.isdir(year_path):
                for month_folder in os.listdir(year_path):
                    month_path = os.path.join(year_path, month_folder)
                    if os.path.isdir(month_path):
                        for file in os.listdir(month_path):
                            if file.endswith(('.pdf', '.png', '.jpg', '.jpeg')):
                                holerites.append({
                                    'ano': year_folder,
                                    'mes': month_folder,
                                    'arquivo': file,
                                    'path': os.path.join(year_folder, month_folder, file)
                                })
    
    return render_template('motorista.html', motorista=motorista, alertas=alertas, holerites=holerites)

@app.route('/lista')
def lista():
    """Página de listagem de motoristas"""
    motoristas = get_motoristas()
    
    # Adicionar informações de vencimento
    hoje = datetime.now().date()
    for motorista in motoristas:
        # Garantir que o campo status existe
        if 'status' not in motorista:
            motorista['status'] = 'ativo'
        if 'tipo_vinculo' not in motorista:
            motorista['tipo_vinculo'] = 'registrado'
            
        motorista['status_cnh'] = 'ok'
        motorista['status_curso'] = 'ok'
        
        if motorista.get('validade_cnh'):
            try:
                validade_cnh = datetime.strptime(motorista['validade_cnh'], '%Y-%m-%d').date()
                if validade_cnh < hoje:
                    motorista['status_cnh'] = 'vencido'
                elif validade_cnh <= hoje + timedelta(days=30):
                    motorista['status_cnh'] = 'vencendo'
            except ValueError:
                pass
        
        if motorista.get('validade_curso'):
            try:
                validade_curso = datetime.strptime(motorista['validade_curso'], '%Y-%m-%d').date()
                if validade_curso < hoje:
                    motorista['status_curso'] = 'vencido'
                elif validade_curso <= hoje + timedelta(days=30):
                    motorista['status_curso'] = 'vencendo'
            except ValueError:
                pass
    
    return render_template('lista.html', motoristas=motoristas)

@app.route('/upload_holerite/<id>', methods=['POST'])
def upload_holerite(id):
    """Upload de holerite"""
    try:
        motorista = get_motorista_by_id(id)
        if not motorista:
            return jsonify({'error': 'Motorista não encontrado'}), 404
        
        ano = request.form.get('ano')
        mes = request.form.get('mes')
        
        if not ano or not mes:
            return jsonify({'error': 'Ano e mês são obrigatórios'}), 400
        
        if 'holerite' not in request.files:
            return jsonify({'error': 'Nenhum arquivo enviado'}), 400
        
        file = request.files['holerite']
        if file.filename == '':
            return jsonify({'error': 'Nenhum arquivo selecionado'}), 400
        
        if file and allowed_file(file.filename):
            # Criar pasta do holerite
            holerite_folder = os.path.join(app.config['UPLOAD_FOLDER'], id, 'holerites', ano, mes)
            os.makedirs(holerite_folder, exist_ok=True)
            
            extensao = file.filename.rsplit('.', 1)[1].lower()
            filename = f"holerite_{ano}_{mes}.{extensao}"
            file_path = os.path.join(holerite_folder, filename)
            file.save(file_path)
            
            app.logger.info(f"Holerite salvo: {file_path}")
            return jsonify({'success': True, 'message': 'Holerite enviado com sucesso!'})
        
        return jsonify({'error': 'Tipo de arquivo não permitido'}), 400
        
    except Exception as e:
        app.logger.error(f"Erro ao fazer upload do holerite: {str(e)}")
        return jsonify({'error': 'Erro interno do servidor'}), 500

@app.route('/download_arquivo/<id>/<tipo>/<path:arquivo>')
def download_arquivo(id, tipo, arquivo):
    """Download de arquivo"""
    try:
        # A lógica para download de arquivos de ônibus pode ser adicionada aqui no futuro
        motorista = get_motorista_by_id(id)
        if not motorista:
            flash('Motorista não encontrado', 'error')
            return redirect(url_for('index'))
        
        if tipo == 'foto':
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], id, arquivo)
        elif tipo == 'documento':
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], id, 'documentos', arquivo)
        elif tipo == 'holerite':
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], id, 'holerites', arquivo)
        elif tipo == 'onibus_doc':
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'onibus', id, arquivo)
        else:
            flash('Tipo de arquivo inválido', 'error')
            return redirect(url_for('motorista', id=id))
        
        if os.path.exists(file_path):
            return send_file(file_path, as_attachment=False) # 'False' para abrir no navegador
        else:
            flash('Arquivo não encontrado', 'error')
            # Decidir para onde redirecionar em caso de erro
            # Poderia ser a lista de ônibus ou de motoristas
            return redirect(request.referrer or url_for('index'))
            
    except Exception as e:
        app.logger.error(f"Erro ao fazer download: {str(e)}")
        flash('Erro ao fazer download do arquivo', 'error')
        return redirect(request.referrer or url_for('index'))


@app.route('/backup')
def backup():
    """Criar backup dos dados"""
    try:
        backup_path = create_backup()
        flash('Backup criado com sucesso! O arquivo será baixado automaticamente.', 'success')
        
        # Enviar arquivo e limpar após download
        def remove_file(response):
            try:
                if os.path.exists(backup_path):
                    os.remove(backup_path)
                    app.logger.info(f"Arquivo de backup removido: {backup_path}")
            except Exception as e:
                app.logger.error(f"Erro ao remover arquivo de backup: {str(e)}")
            return response
        
        return send_file(backup_path, as_attachment=True, download_name=os.path.basename(backup_path))
    except Exception as e:
        app.logger.error(f"Erro ao criar backup: {str(e)}")
        flash('Erro ao criar backup', 'error')
        return redirect(url_for('index'))

@app.route('/buscar')
def buscar():
    """Buscar motoristas"""
    query = request.args.get('q', '').lower()
    motoristas = get_motoristas()
    
    if query:
        motoristas = [m for m in motoristas if 
                     query in m.get('nome', '').lower() or 
                     query in m.get('cpf', '')]
    
    return jsonify(motoristas)

@app.route('/toggle_status/<id>', methods=['POST'])
def toggle_status(id):
    """Alterar status do motorista (ativo/inativo)"""
    try:
        motorista = get_motorista_by_id(id)
        if not motorista:
            return jsonify({'error': 'Motorista não encontrado'}), 404
        
        data = request.get_json()
        novo_status = data.get('status')
        
        if novo_status not in ['ativo', 'inativo']:
            return jsonify({'error': 'Status inválido'}), 400
        
        motorista['status'] = novo_status
        
        if save_motorista(motorista): # Supondo que save_motorista atualize o registro
            acao = 'ativado' if novo_status == 'ativo' else 'desativado'
            app.logger.info(f"Motorista {motorista['nome']} {acao}")
            return jsonify({'success': True, 'message': f'Motorista {acao} com sucesso!'})
        else:
            return jsonify({'error': 'Erro ao salvar alterações'}), 500
            
    except Exception as e:
        app.logger.error(f"Erro ao alterar status: {str(e)}")
        return jsonify({'error': 'Erro interno do servidor'}), 500

@app.route('/delete_motorista/<id>', methods=['DELETE'])
def delete_motorista(id):
    """Excluir motorista permanentemente"""
    try:
        motorista = get_motorista_by_id(id)
        if not motorista:
            return jsonify({'error': 'Motorista não encontrado'}), 404
        
        # Excluir arquivos físicos
        motorista_folder = os.path.join(app.config['UPLOAD_FOLDER'], id)
        if os.path.exists(motorista_folder):
            shutil.rmtree(motorista_folder)
            app.logger.info(f"Pasta do motorista excluída: {motorista_folder}")
        
        # Remover do JSON
        motoristas = get_motoristas()
        motoristas = [m for m in motoristas if m['id'] != id]
        
        with open('data/motoristas.json', 'w', encoding='utf-8') as f:
            json.dump(motoristas, f, indent=2, ensure_ascii=False)
        
        app.logger.info(f"Motorista {motorista['nome']} excluído permanentemente")
        return jsonify({'success': True, 'message': 'Motorista excluído com sucesso!'})
        
    except Exception as e:
        app.logger.error(f"Erro ao excluir motorista: {str(e)}")
        return jsonify({'error': 'Erro interno do servidor'}), 500

# --- NOVAS ROTAS PARA ÔNIBUS ---

@app.route('/cadastro_onibus', methods=['GET', 'POST'])
def cadastro_onibus():
    """Página de cadastro de ônibus"""
    if request.method == 'POST':
        try:
            onibus_id = str(uuid.uuid4())
            onibus_folder = os.path.join(app.config['UPLOAD_FOLDER'], 'onibus', onibus_id)
            os.makedirs(onibus_folder, exist_ok=True)

            onibus_data = {
                'id': onibus_id,
                'placa': request.form.get('placa'),
                'renavam': request.form.get('renavam'),
                'validade_crlv': request.form.get('validade_crlv'),
                'validade_seguro': request.form.get('validade_seguro'),
                'validade_lit': request.form.get('validade_lit'),
                'validade_ta_sp': request.form.get('validade_ta_sp'),
                'data_cadastro': datetime.now().isoformat(),
                'arquivos': {}
            }

            # Processar upload dos arquivos
            documentos_onibus = ['crlv', 'seguro', 'lit', 'ta_sp', 'mapa_poltrona']
            for doc_tipo in documentos_onibus:
                if doc_tipo in request.files:
                    file = request.files[doc_tipo]
                    if file and file.filename and allowed_file(file.filename):
                        filename = secure_filename(file.filename)
                        file.save(os.path.join(onibus_folder, filename))
                        onibus_data['arquivos'][doc_tipo] = filename

            # Lidar com múltiplas fotos para o book
            if 'book_fotos' in request.files:
                book_files = request.files.getlist('book_fotos')
                book_filenames = []
                for file in book_files:
                    if file and file.filename and allowed_file(file.filename):
                        filename = secure_filename(file.filename)
                        file.save(os.path.join(onibus_folder, filename))
                        book_filenames.append(filename)
                if book_filenames:
                    onibus_data['arquivos']['book_fotos'] = book_filenames

            save_onibus(onibus_data)
            flash('Ônibus cadastrado com sucesso!', 'success')
            return redirect(url_for('lista_onibus'))

        except Exception as e:
            app.logger.error(f"Erro ao cadastrar ônibus: {str(e)}")
            flash('Erro ao cadastrar ônibus. Tente novamente.', 'error')
            return redirect(url_for('cadastro_onibus'))

    return render_template('cadastro_onibus.html')


@app.route('/lista_onibus')
def lista_onibus():
    """Página de listagem de ônibus"""
    onibus_lista = get_onibus_lista()
    
    for onibus in onibus_lista:
        onibus['status_crlv'] = calcular_status_documento(onibus.get('validade_crlv'))
        onibus['status_seguro'] = calcular_status_documento(onibus.get('validade_seguro'))
        onibus['status_lit'] = calcular_status_documento(onibus.get('validade_lit'))
        onibus['status_ta_sp'] = calcular_status_documento(onibus.get('validade_ta_sp'))

    return render_template('lista_onibus.html', onibus_lista=onibus_lista)

@app.route('/onibus/<id>')
def onibus(id):
    """Página de detalhes do ônibus"""
    veiculo = get_onibus_by_id(id)
    if not veiculo:
        flash('Ônibus não encontrado', 'error')
        return redirect(url_for('lista_onibus'))
    
    # Adicionar os status para exibição na página de detalhes
    veiculo['status_crlv'] = calcular_status_documento(veiculo.get('validade_crlv'))
    veiculo['status_seguro'] = calcular_status_documento(veiculo.get('validade_seguro'))
    veiculo['status_lit'] = calcular_status_documento(veiculo.get('validade_lit'))
    veiculo['status_ta_sp'] = calcular_status_documento(veiculo.get('validade_ta_sp'))
    
    return render_template('onibus.html', onibus=veiculo)



