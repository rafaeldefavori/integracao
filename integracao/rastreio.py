"""Identificadores permanentes. Origem -1 representa o portal antes do recebimento."""
def registrar(c,origem,pedido,chave):
    # Mesmo em importações concorrentes, o par (origem,pedido) tem apenas um número.
    return c.execute("""SET NOCOUNT ON;
        DECLARE @o int=?,@p bigint=?,@ch bigint=?,@r bigint,@f bigint,@s int;
        SELECT @r=numero FROM dbo.IntegradorNumeroReq WITH(UPDLOCK,HOLDLOCK) WHERE origem=@o AND pedido=@p;
        IF @r IS NULL BEGIN INSERT dbo.IntegradorNumeroReq(origem,pedido) VALUES(@o,@p); SET @r=SCOPE_IDENTITY(); END;
        SELECT @f=numero,@s=seq FROM dbo.IntegradorNumeroFrasco WHERE requisicao=@r AND chave=@ch;
        IF @f IS NULL BEGIN
          SELECT @s=ISNULL(MAX(seq),0)+1 FROM dbo.IntegradorNumeroFrasco WHERE requisicao=@r;
          INSERT dbo.IntegradorNumeroFrasco(requisicao,chave,seq) VALUES(@r,@ch,@s); SET @f=SCOPE_IDENTITY();
        END;
        SELECT @r requisicao,@f frasco,@s seq""",origem,pedido,chave).fetchone()

def tasy(c,origem,pedido,sequencia):
    registrar(c,origem,pedido,sequencia)
    slots=c.execute("""SELECT id_item_pedido FROM dbo.IntegradorFilaTasy WHERE id_origem_int=? AND sequencia_id=?
        ORDER BY id_item_pedido%2,id_item_pedido""",origem,sequencia).fetchall()
    mapped=dict(c.execute("SELECT item,chave FROM dbo.IntegradorTasyMaterial WHERE origem=? AND sequencia=?",origem,sequencia).fetchall())
    used={mapped[i] for (i,) in slots if i in mapped}
    for (i,) in slots:
        if i in mapped:continue
        chave=sequencia if sequencia not in used else -i
        registrar(c,origem,pedido,chave)
        used.add(chave)
        c.execute("INSERT dbo.IntegradorTasyMaterial(origem,sequencia,item,chave) VALUES(?,?,?,?)",origem,sequencia,i,chave)
