					      buf);
}

static int qca_ppe_setup(struct dsa_switch *ds)
{
	struct qca_ppe_priv *priv = ds_to_priv(ds);
	int num_ports = ds->num_ports;
	struct dsa_port *dp;
	u32 frame_size;
	u32 port_mask;
	u32 val;
	int i, ret;

	port_mask = BIT(num_ports) - 1;
	frame_size = PPE_DEFAULT_MTU + 2 * VLAN_HLEN;

	for (i = 0; i < num_ports; i++)
		priv->port_vsi[i] = 0;
